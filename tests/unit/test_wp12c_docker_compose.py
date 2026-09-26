"""R2 WP12-C: static validation of the Dockerfiles, compose file and .dockerignore.

This test never invokes Docker. It parses ``deploy/compose.example.yaml`` and
every ``deploy/docker/*.Dockerfile`` as text/YAML and checks the WP12-C brief's
static rules. Each rule has a paired failure test that mutates an in-memory
copy of the parsed structures and asserts the validator rejects it, so a
future edit that silently drops a rule is caught even though this test never
builds an image.

QA fix round (2026-09-26): adds the pip-install literal check (P1), a
drive-letter/absolute-source-aware volume parser (P2), ``.tmp``/``build`` to
the forbidden COPY/ADD segments (P3), and a models-mount check that covers
every service that needs ``models/`` instead of only ``sam3`` (P4).

PM follow-up (2026-09-26): adds a rule rejecting any Dockerfile reference to
``requirements-dev.txt`` (test/lint tooling must never ship in a runtime
image); each image now installs the build backend from the dedicated
``requirements-build.txt`` instead.
"""

from __future__ import annotations

import re
import shlex
from dataclasses import dataclass, field
from pathlib import Path

import pytest
import yaml


@dataclass
class DockerfileFacts:
    """Parsed facts about one Dockerfile, independent of a real Docker build."""

    path: Path
    lines: list[str]

    def from_lines(self) -> list[str]:
        return [ln for ln in self.lines if ln.strip().upper().startswith("FROM ")]

    def copy_add_lines(self) -> list[str]:
        return [
            ln
            for ln in self.lines
            if ln.strip().upper().startswith("COPY ") or ln.strip().upper().startswith("ADD ")
        ]

    def user_directives(self) -> list[str]:
        return [ln.strip() for ln in self.lines if ln.strip().upper().startswith("USER ")]

    def copied_source_filenames(self) -> set[str]:
        """Basenames of every file a COPY/ADD line brings into the build context."""

        names: set[str] = set()
        for line in self.copy_add_lines():
            tokens = line.strip().split()[1:]
            if len(tokens) < 2:
                continue
            for token in tokens[:-1]:
                names.add(Path(token).name)
        return names

    def run_commands(self) -> list[str]:
        """Join backslash-continued RUN blocks and split each on ``&&``."""

        commands: list[str] = []
        buffer: list[str] | None = None
        for raw in self.lines:
            line = raw.rstrip("\n")
            if buffer is None:
                if line.strip().upper().startswith("RUN "):
                    fragment = _strip_continuation(line.strip()[4:])
                    buffer = [fragment]
                    if not line.rstrip().endswith("\\"):
                        commands.extend(_split_shell_and(" ".join(buffer)))
                        buffer = None
                continue
            fragment = _strip_continuation(line.strip())
            buffer.append(fragment)
            if not line.rstrip().endswith("\\"):
                commands.extend(_split_shell_and(" ".join(buffer)))
                buffer = None
        return commands


def _strip_continuation(fragment: str) -> str:
    fragment = fragment.strip()
    if fragment.endswith("\\"):
        fragment = fragment[:-1].rstrip()
    return fragment


def _split_shell_and(command: str) -> list[str]:
    return [part.strip() for part in command.split("&&") if part.strip()]


def _read_dockerfile(path: Path) -> DockerfileFacts:
    text = path.read_text(encoding="utf-8")
    assert "\r" not in text, f"{path} must be LF-only"
    return DockerfileFacts(path=path, lines=text.splitlines())


_FORBIDDEN_COPY_SEGMENTS = (
    ".secrets",
    "models/",
    "runs/",
    ".cache",
    ".venv",
    "wheelhouse",
    "data/",
    ".tmp",
    "build/",
)

# A pip-install command is clean only if every token is one of these bare
# flags, an ``--index-url <url>`` pair, an ``-r <file>`` pair whose file was
# actually COPYed into this Dockerfile's build context, or the literal ``.``
# (the local project build target). Anything else — an inline
# ``pkg==1.2.3``, a bare package name, or a ``pkg @ git+...@<sha>`` literal —
# is a violation (QA fix round P1).
_BARE_PIP_FLAGS = {"--no-cache-dir", "--no-build-isolation", "--no-deps"}


def _validate_pip_install_tokens(tokens: list[str], tracked_files: set[str]) -> list[str]:
    issues: list[str] = []
    rest = tokens[2:]
    saw_source = False
    i = 0
    while i < len(rest):
        token = rest[i]
        if token in _BARE_PIP_FLAGS:
            i += 1
            continue
        if token == "--index-url":
            i += 2
            continue
        if token == "-r":
            if i + 1 >= len(rest):
                issues.append("`-r` flag with no file argument")
                break
            filename = rest[i + 1]
            if filename not in tracked_files:
                issues.append(f"`-r {filename}` does not name a file COPYed into this Dockerfile")
            saw_source = True
            i += 2
            continue
        if token == ".":
            saw_source = True
            i += 1
            continue
        issues.append(f"inline package/version literal in pip install: {token!r}")
        i += 1
    if not saw_source:
        issues.append("pip install has no `-r <file>` or `.` source")
    return issues


# A runtime image must never install the dev/test/lint profile (PM follow-up,
# WP12-C): the build backend it might need comes only from the dedicated
# requirements-build.txt. Checked as a plain substring across every line so it
# also catches a bare COPY of the file even without a paired pip install.
_FORBIDDEN_REQUIREMENTS_FILE = "requirements-dev.txt"


def validate_dockerfile(facts: DockerfileFacts) -> list[str]:
    """Return a list of violation strings; empty means the Dockerfile is clean."""

    issues: list[str] = []

    # Only inspect actual instructions (COPY/ADD and RUN command tokens), not
    # comment lines, so an explanatory comment about *avoiding*
    # requirements-dev.txt does not itself trip this rule.
    for line in facts.copy_add_lines():
        if _FORBIDDEN_REQUIREMENTS_FILE in line:
            issues.append(
                "references requirements-dev.txt (test/lint tooling must never "
                f"ship in a runtime image): {line.strip()!r}"
            )
    for command in facts.run_commands():
        try:
            command_tokens = shlex.split(command)
        except ValueError:
            command_tokens = command.split()
        if any(_FORBIDDEN_REQUIREMENTS_FILE in token for token in command_tokens):
            issues.append(
                "references requirements-dev.txt (test/lint tooling must never "
                f"ship in a runtime image): {command!r}"
            )

    for line in facts.from_lines():
        match = re.match(r"(?i)^FROM\s+(\S+)", line.strip())
        image_ref = match.group(1) if match else ""
        if "@sha256:" not in image_ref:
            issues.append(f"undigested base image: {line.strip()!r}")

    for line in facts.copy_add_lines():
        lowered = line.lower()
        for segment in _FORBIDDEN_COPY_SEGMENTS:
            if segment in lowered:
                issues.append(f"forbidden COPY/ADD of project artifacts: {line.strip()!r}")

    user_directives = facts.user_directives()
    if not user_directives:
        issues.append("no USER directive: image would run as root")
    else:
        last_user = user_directives[-1].split(maxsplit=1)[1].strip()
        if last_user in {"root", "0", "0:0"}:
            issues.append(f"final USER directive is root: {last_user!r}")

    tracked_files = facts.copied_source_filenames()
    for command in facts.run_commands():
        try:
            tokens = shlex.split(command)
        except ValueError:
            continue
        if len(tokens) >= 2 and tokens[0] == "pip" and tokens[1] == "install":
            issues.extend(_validate_pip_install_tokens(tokens, tracked_files))

    return issues


def validate_dockerignore(lines: list[str]) -> list[str]:
    required = {".secrets", "models", "runs", ".tmp", ".cache", ".venv", "wheelhouse", ".git"}
    present = {
        ln.strip().strip("/").rstrip("*").rstrip("/")
        for ln in lines
        if ln.strip() and not ln.startswith("#")
    }
    missing = sorted(
        name for name in required if not any(name == p or f"{name}/" == f"{p}/" for p in present)
    )
    return [f"missing .dockerignore exclusion: {name}" for name in missing]


@dataclass
class ComposeFacts:
    compose_dir: Path
    project_root: Path
    document: dict = field(default_factory=dict)


# Services whose serve command loads a local model and therefore needs a
# read-only models/ mount (QA fix round P4: was checked only for sam3).
_MODEL_MOUNT_SERVICES = {"sam3", "editor-sdxl", "embedding", "vlm"}

_DRIVE_LETTER_SOURCE_RE = re.compile(r"^[A-Za-z]:[\\/]")


def _is_non_relative_source(source: str) -> bool:
    """True for a Windows drive-letter path, a UNC path or a POSIX absolute path.

    A compose bind mount source must be a path relative to the compose file's
    own directory that resolves inside the project root; none of these three
    forms can ever satisfy that (QA fix round P2).
    """

    return (
        source.startswith("/")
        or source.startswith("\\\\")
        or bool(_DRIVE_LETTER_SOURCE_RE.match(source))
    )


def _parse_volume(volume: str) -> tuple[str, str, str]:
    """Split a compose short-syntax volume string into (source, target, flag).

    A naive ``str.split(":")`` breaks on a Windows drive-letter source such as
    ``C:/Windows:/app/x:ro``, because the drive letter itself contains a
    colon. This parser special-cases a single-letter first segment followed
    by a path-separator-leading second segment as a drive-letter path.
    """

    parts = str(volume).split(":")
    if len(parts) >= 2 and len(parts[0]) == 1 and parts[0].isalpha() and parts[1][:1] in "/\\":
        source = parts[0] + ":" + parts[1]
        rest = parts[2:]
    else:
        source = parts[0]
        rest = parts[1:]
    target = rest[0] if rest else ""
    flag = rest[1] if len(rest) > 1 else ""
    return source, target, flag


def _resolve_mount_path(compose_dir: Path, source: str) -> Path:
    return (compose_dir / source).resolve()


def validate_compose(facts: ComposeFacts, configs_dir: Path) -> list[str]:
    issues: list[str] = []
    services = facts.document.get("services", {})
    if not services:
        issues.append("compose file declares no services")
        return issues

    for name, service in services.items():
        command = service.get("command", [])
        if "--config" not in command:
            issues.append(f"{name}: command does not reference a --config profile")
        else:
            idx = command.index("--config")
            container_config_path = str(command[idx + 1])
            profile_name = Path(container_config_path).name
            profile_path = configs_dir / "services" / profile_name
            if not profile_path.is_file():
                issues.append(f"{name}: command references a missing profile: {profile_name}")

        volumes = service.get("volumes", [])
        has_models_mount = False
        has_secrets_mount = False
        has_lease_mount = False
        for volume in volumes:
            source, target, flag = _parse_volume(volume)
            if _is_non_relative_source(source):
                issues.append(f"{name}: mount source is not a project-relative path: {source!r}")
            else:
                resolved = _resolve_mount_path(facts.compose_dir, source)
                try:
                    resolved.relative_to(facts.project_root)
                except ValueError:
                    issues.append(f"{name}: mount source escapes the project root: {source!r}")
            if target.rstrip("/") == "/app/models":
                has_models_mount = True
                if flag != "ro":
                    issues.append(f"{name}: models mount is not read-only")
            if target.rstrip("/") == "/app/.secrets":
                has_secrets_mount = True
                if flag != "ro":
                    issues.append(f"{name}: .secrets mount is not read-only")
            if target.rstrip("/") == "/app/.tmp/gpu-leases":
                has_lease_mount = True

        uses_gpu = bool(
            service.get("deploy", {}).get("resources", {}).get("reservations", {}).get("devices")
        )
        if uses_gpu and not has_lease_mount:
            issues.append(f"{name}: GPU service is missing the shared .tmp/gpu-leases volume")
        if name in _MODEL_MOUNT_SERVICES and not has_models_mount:
            issues.append(f"{name}: expected a read-only models mount")
        if not has_secrets_mount and service.get("volumes"):
            # Every service in this compose file talks to at least one keyed
            # downstream or serves its own inbound key; a service that mounts
            # nothing from .secrets/ cannot load any configured key/cert path.
            issues.append(f"{name}: missing a read-only .secrets mount")

    return issues


DEPLOY_DIR = Path(__file__).resolve().parents[2] / "deploy"
PROJECT_ROOT = Path(__file__).resolve().parents[2]
DOCKER_DIR = DEPLOY_DIR / "docker"
COMPOSE_PATH = DEPLOY_DIR / "compose.example.yaml"
DOCKERIGNORE_PATH = PROJECT_ROOT / ".dockerignore"


def _all_dockerfiles() -> list[Path]:
    paths = sorted(DOCKER_DIR.glob("*.Dockerfile"))
    assert paths, "expected at least one Dockerfile under deploy/docker/"
    return paths


def _load_compose_facts() -> ComposeFacts:
    document = yaml.safe_load(COMPOSE_PATH.read_text(encoding="utf-8"))
    return ComposeFacts(compose_dir=DEPLOY_DIR, project_root=PROJECT_ROOT, document=document)


def _minimal_service(**overrides: object) -> dict:
    base = {
        "command": [
            "sam3-serve",
            "--project-root",
            "/app",
            "--config",
            "/app/configs/services/sam3.example.yaml",
        ],
        "volumes": ["../models:/app/models:ro", "../.secrets:/app/.secrets:ro"],
    }
    base.update(overrides)
    return base


def test_every_dockerfile_is_clean() -> None:
    for path in _all_dockerfiles():
        facts = _read_dockerfile(path)
        issues = validate_dockerfile(facts)
        assert issues == [], f"{path.name}: {issues}"


def test_dockerignore_excludes_every_required_category() -> None:
    lines = DOCKERIGNORE_PATH.read_text(encoding="utf-8").splitlines()
    issues = validate_dockerignore(lines)
    assert issues == [], issues


def test_compose_file_is_clean() -> None:
    facts = _load_compose_facts()
    issues = validate_compose(facts, PROJECT_ROOT / "configs")
    assert issues == [], issues


def test_compose_every_service_references_an_existing_standalone_profile() -> None:
    facts = _load_compose_facts()
    for name, service in facts.document["services"].items():
        command = service["command"]
        idx = command.index("--config")
        profile_name = Path(str(command[idx + 1])).name
        profile_path = PROJECT_ROOT / "configs" / "services" / profile_name
        assert profile_path.is_file(), f"{name}: {profile_path} does not exist"


# --- Failure tests: one mutated in-memory copy per rule ---------------------


def test_rejects_an_undigested_base_image() -> None:
    facts = DockerfileFacts(
        path=Path("mutated.Dockerfile"),
        lines=["FROM python:3.12-slim", "USER nonroot"],
    )
    issues = validate_dockerfile(facts)
    assert any("undigested base image" in issue for issue in issues)


def test_rejects_copy_of_secrets() -> None:
    facts = DockerfileFacts(
        path=Path("mutated.Dockerfile"),
        lines=[
            "FROM python:3.12-slim@sha256:" + "0" * 64,
            "COPY .secrets/ /app/.secrets/",
            "USER nonroot",
        ],
    )
    issues = validate_dockerfile(facts)
    assert any("forbidden COPY/ADD" in issue for issue in issues)


def test_rejects_copy_of_models() -> None:
    facts = DockerfileFacts(
        path=Path("mutated.Dockerfile"),
        lines=[
            "FROM python:3.12-slim@sha256:" + "0" * 64,
            "COPY models/editors /app/models/editors",
            "USER nonroot",
        ],
    )
    issues = validate_dockerfile(facts)
    assert any("forbidden COPY/ADD" in issue for issue in issues)


def test_rejects_copy_of_tmp() -> None:
    facts = DockerfileFacts(
        path=Path("mutated.Dockerfile"),
        lines=[
            "FROM python:3.12-slim@sha256:" + "0" * 64,
            "COPY .tmp/state.json /app/.tmp/state.json",
            "USER nonroot",
        ],
    )
    issues = validate_dockerfile(facts)
    assert any("forbidden COPY/ADD" in issue for issue in issues)


def test_rejects_copy_of_build() -> None:
    facts = DockerfileFacts(
        path=Path("mutated.Dockerfile"),
        lines=[
            "FROM python:3.12-slim@sha256:" + "0" * 64,
            "COPY build/artifact.whl /app/build/artifact.whl",
            "USER nonroot",
        ],
    )
    issues = validate_dockerfile(facts)
    assert any("forbidden COPY/ADD" in issue for issue in issues)


def test_rejects_a_root_runtime_user() -> None:
    facts = DockerfileFacts(
        path=Path("mutated.Dockerfile"),
        lines=["FROM python:3.12-slim@sha256:" + "0" * 64, "USER root"],
    )
    issues = validate_dockerfile(facts)
    assert any("root" in issue for issue in issues)


def test_rejects_a_missing_user_directive() -> None:
    facts = DockerfileFacts(
        path=Path("mutated.Dockerfile"),
        lines=["FROM python:3.12-slim@sha256:" + "0" * 64],
    )
    issues = validate_dockerfile(facts)
    assert any("no USER directive" in issue for issue in issues)


def test_rejects_an_inline_pinned_package_in_pip_install() -> None:
    facts = DockerfileFacts(
        path=Path("mutated.Dockerfile"),
        lines=[
            "FROM python:3.12-slim@sha256:" + "0" * 64,
            "COPY requirements.txt ./",
            "RUN pip install --no-cache-dir -r requirements.txt torch==2.14.0+cu130",
            "USER nonroot",
        ],
    )
    issues = validate_dockerfile(facts)
    assert any(
        "inline package/version literal" in issue and "torch==2.14.0+cu130" in issue
        for issue in issues
    )


def test_rejects_an_inline_git_pin_in_pip_install() -> None:
    facts = DockerfileFacts(
        path=Path("mutated.Dockerfile"),
        lines=[
            "FROM python:3.12-slim@sha256:" + "0" * 64,
            "COPY requirements.txt ./",
            (
                "RUN pip install --no-cache-dir --no-deps "
                '"weellm @ git+https://example.invalid/weellm.git@0123456789abc"'
            ),
            "USER nonroot",
        ],
    )
    issues = validate_dockerfile(facts)
    assert any("inline package/version literal" in issue for issue in issues)


def test_rejects_a_pip_install_r_of_an_uncopied_file() -> None:
    facts = DockerfileFacts(
        path=Path("mutated.Dockerfile"),
        lines=[
            "FROM python:3.12-slim@sha256:" + "0" * 64,
            "RUN pip install --no-cache-dir -r requirements-never-copied.txt",
            "USER nonroot",
        ],
    )
    issues = validate_dockerfile(facts)
    assert any("does not name a file COPYed" in issue for issue in issues)


def test_accepts_a_multiline_pip_install_from_tracked_files_only() -> None:
    facts = DockerfileFacts(
        path=Path("mutated.Dockerfile"),
        lines=[
            "FROM python:3.12-slim@sha256:" + "0" * 64,
            "COPY requirements.txt requirements-build.txt ./",
            "RUN pip install --no-cache-dir -r requirements-build.txt \\",
            "    && pip install --no-cache-dir --index-url https://example.invalid/cu130 \\",
            "       -r requirements.txt",
            "COPY pyproject.toml ./",
            "COPY src ./src",
            "RUN pip install --no-cache-dir --no-build-isolation .",
            "USER nonroot",
        ],
    )
    issues = validate_dockerfile(facts)
    assert issues == []


def test_rejects_installing_requirements_dev_txt() -> None:
    facts = DockerfileFacts(
        path=Path("mutated.Dockerfile"),
        lines=[
            "FROM python:3.12-slim@sha256:" + "0" * 64,
            "COPY requirements.txt requirements-dev.txt ./",
            "RUN pip install --no-cache-dir -r requirements-dev.txt",
            "USER nonroot",
        ],
    )
    issues = validate_dockerfile(facts)
    assert any("requirements-dev.txt" in issue for issue in issues)


def test_rejects_a_dockerignore_missing_an_exclusion() -> None:
    lines = [".secrets", "models", "runs", ".cache", ".venv", "wheelhouse", ".git"]
    issues = validate_dockerignore(lines)
    assert any(".tmp" in issue for issue in issues)


def test_rejects_a_mount_outside_the_project_root() -> None:
    facts = _load_compose_facts()
    facts.document = {
        "services": {
            "sam3": _minimal_service(volumes=["../../outside-project:/app/outside:ro"]),
        }
    }
    issues = validate_compose(facts, PROJECT_ROOT / "configs")
    assert any("escapes the project root" in issue for issue in issues)


def test_rejects_a_windows_drive_letter_source() -> None:
    facts = _load_compose_facts()
    facts.document = {
        "services": {
            "sam3": _minimal_service(volumes=["C:/Windows:/app/models:ro"]),
        }
    }
    issues = validate_compose(facts, PROJECT_ROOT / "configs")
    assert any("not a project-relative path" in issue for issue in issues)


def test_rejects_an_absolute_posix_source() -> None:
    facts = _load_compose_facts()
    facts.document = {
        "services": {
            "sam3": _minimal_service(volumes=["/etc/passwd:/app/models:ro"]),
        }
    }
    issues = validate_compose(facts, PROJECT_ROOT / "configs")
    assert any("not a project-relative path" in issue for issue in issues)


def test_rejects_a_dotdot_escape_from_the_project_root() -> None:
    facts = _load_compose_facts()
    facts.document = {
        "services": {
            "sam3": _minimal_service(volumes=["../../../outside:/app/models:ro"]),
        }
    }
    issues = validate_compose(facts, PROJECT_ROOT / "configs")
    assert any("escapes the project root" in issue for issue in issues)


def test_rejects_a_models_mount_that_is_not_read_only() -> None:
    facts = _load_compose_facts()
    facts.document = {
        "services": {
            "sam3": _minimal_service(
                volumes=["../models:/app/models", "../.secrets:/app/.secrets:ro"]
            ),
        }
    }
    issues = validate_compose(facts, PROJECT_ROOT / "configs")
    assert any("models mount is not read-only" in issue for issue in issues)


def test_rejects_a_secrets_mount_that_is_not_read_only() -> None:
    facts = _load_compose_facts()
    facts.document = {
        "services": {
            "sam3": _minimal_service(
                volumes=["../models:/app/models:ro", "../.secrets:/app/.secrets"]
            ),
        }
    }
    issues = validate_compose(facts, PROJECT_ROOT / "configs")
    assert any(".secrets mount is not read-only" in issue for issue in issues)


def test_rejects_a_gpu_service_missing_the_shared_lease_volume() -> None:
    facts = _load_compose_facts()
    facts.document = {
        "services": {
            "sam3": _minimal_service(
                deploy={
                    "resources": {
                        "reservations": {"devices": [{"driver": "nvidia", "device_ids": ["0"]}]}
                    }
                }
            ),
        }
    }
    issues = validate_compose(facts, PROJECT_ROOT / "configs")
    assert any("shared .tmp/gpu-leases volume" in issue for issue in issues)


def test_rejects_a_non_sam3_service_missing_the_models_mount() -> None:
    facts = _load_compose_facts()
    facts.document = {
        "services": {
            "embedding": _minimal_service(
                command=[
                    "embedding-serve",
                    "--project-root",
                    "/app",
                    "--config",
                    "/app/configs/services/embedding.example.yaml",
                ],
                volumes=["../.secrets:/app/.secrets:ro"],
            ),
        }
    }
    issues = validate_compose(facts, PROJECT_ROOT / "configs")
    assert any("expected a read-only models mount" in issue for issue in issues)


def test_rejects_a_service_whose_profile_does_not_exist() -> None:
    facts = _load_compose_facts()
    facts.document = {
        "services": {
            "sam3": _minimal_service(
                command=[
                    "sam3-serve",
                    "--project-root",
                    "/app",
                    "--config",
                    "/app/configs/services/does-not-exist.yaml",
                ]
            ),
        }
    }
    issues = validate_compose(facts, PROJECT_ROOT / "configs")
    assert any("references a missing profile" in issue for issue in issues)


def test_rejects_a_service_with_no_config_command() -> None:
    facts = _load_compose_facts()
    facts.document = {
        "services": {"sam3": _minimal_service(command=["sam3-serve"])},
    }
    issues = validate_compose(facts, PROJECT_ROOT / "configs")
    assert any("does not reference a --config profile" in issue for issue in issues)


@pytest.mark.parametrize("dockerfile_path", _all_dockerfiles(), ids=lambda p: p.name)
def test_each_real_dockerfile_pins_torch_or_python_via_digest(dockerfile_path: Path) -> None:
    facts = _read_dockerfile(dockerfile_path)
    from_lines = facts.from_lines()
    assert from_lines, f"{dockerfile_path.name} has no FROM line"
    assert all("@sha256:" in ln for ln in from_lines)
