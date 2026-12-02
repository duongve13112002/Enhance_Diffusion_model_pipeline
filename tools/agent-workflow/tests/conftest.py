"""Shared test settings for tools/agent-workflow/tests.

Property-based tests (decision 130): the default `ci` profile is derandomized and keeps no example database, so CI
and local runs see the same examples; reviewers hunt with `--hypothesis-profile=explore`. Hypothesis storage stays
under the project-local `.tmp` (as tests/conftest.py).
"""

from __future__ import annotations

import os
import subprocess
import sys
import warnings
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from types import ModuleType

import hypothesis
import pytest
from hypothesis import settings

HOOKS = Path(__file__).resolve().parents[1] / "hooks"
# The guard hooks import their siblings by name (they run with `python -I`).
sys.path.insert(0, str(HOOKS))

hypothesis.configuration.set_hypothesis_home_dir(
    os.environ.get("HYPOTHESIS_STORAGE_DIRECTORY")
    or Path(__file__).resolve().parents[3] / ".tmp" / "hypothesis"
)
settings.register_profile("ci", derandomize=True, database=None, deadline=None)
settings.register_profile("explore", max_examples=2000, database=None, deadline=None)
settings.load_profile("ci")

GITATTRIBUTES = "* text=auto\n*.md text eol=lf\n*.py text eol=lf\n*.txt text eol=lf\n*.png binary\n"


@contextmanager
def copied_hook_import_scope(root: Path) -> Iterator[None]:
    """Isolate copies of hooks that normally run in their own interpreter."""
    root = root.resolve()
    search_path = sys.path.copy()
    loaded = sys.modules.copy()
    try:
        yield
    finally:
        sys.path[:] = search_path
        for name, module in tuple(sys.modules.items()):
            if module is loaded.get(name) or not isinstance(module, ModuleType):
                continue
            origin = vars(module).get("__file__")
            if isinstance(origin, str) and Path(origin).is_relative_to(root):
                if name in loaded:
                    sys.modules[name] = loaded[name]
                else:
                    del sys.modules[name]


@pytest.fixture
def copied_hook_imports(tmp_path: Path) -> Iterator[None]:
    with copied_hook_import_scope(tmp_path):
        yield


def git(repo: Path, *args: str) -> str:
    """Run git in a test-owned fixture repository (never the project repository)."""
    proc = subprocess.run(
        [
            "git",
            "-C",
            str(repo),
            "-c",
            "user.name=guard-test",
            "-c",
            "user.email=guard-test@example.invalid",
            "-c",
            "commit.gpgsign=false",
            "-c",
            "core.autocrlf=false",
            "-c",
            "core.hooksPath=",
            *args,
        ],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert proc.returncode == 0, f"git {args}: {proc.stderr}"
    return proc.stdout


@pytest.fixture
def native_installation_double(monkeypatch):
    """Double installation trust only; Git/parser tests still query owned repos.

    OS permissions and shadow execution require the PM host qualification suite.
    Absolute command binding, explicit cwd and minimal environment remain real.
    """
    import shell_targets

    native = shell_targets.native_authority()
    monkeypatch.setattr(
        native, "resolve", lambda root, command, **kw: Path(native.absolute(command))
    )
    monkeypatch.setattr(
        native, "windows_roots", lambda: (Path("C:/Windows"), Path("C:/Program Files"))
    )


_TEST_LINKS: list[tuple[Path, os.stat_result]] = []


def _remove_link(link: Path, identity: os.stat_result) -> None:
    # The fixture may have moved or removed its link. Keep replacements and linked parents.
    if any(path.is_symlink() or os.path.isjunction(path) for path in reversed(link.parents)):
        warnings.warn(
            f"fixture link kept under a linked parent: {link}", RuntimeWarning, stacklevel=2
        )
        return
    try:
        current = link.lstat()
    except FileNotFoundError:
        return
    if not os.path.samestat(identity, current):
        warnings.warn(
            f"fixture link kept after identity changed: {link}", RuntimeWarning, stacklevel=2
        )
        return
    if os.path.isjunction(link):
        link.rmdir()
    elif link.is_symlink():
        link.unlink()


@pytest.fixture(autouse=True)
def remove_test_links() -> Iterator[None]:
    yield
    while _TEST_LINKS:
        _remove_link(*_TEST_LINKS.pop())


def make_link(link: Path, target: Path, *, record: bool = False) -> bool:
    """Create a directory link. Function-scoped callers may opt into autouse cleanup."""
    try:
        if os.name == "nt":
            import _winapi

            _winapi.CreateJunction(str(target), str(link))
        else:
            link.symlink_to(target, target_is_directory=True)
    except OSError:
        return False
    if record:
        _TEST_LINKS.append((link, link.lstat()))
    return True


@pytest.fixture(scope="session")
def guard_repo(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Path]:
    """A fixture Git repository laid out like the project: tracked `tasks/STATUS.md` and `src/fix.py`, a tracked
    file forced under `.tmp/`, a registered worktree `.tmp/worktrees/wt1`, a junction `.tmp/junction_to_root` to the
    root, and untracked `.tmp/scratch/` and `runs/`."""
    repo = Path(os.path.realpath(tmp_path_factory.mktemp("guard-repo")))
    git(repo, "init", "-q", "-b", "main")
    (repo / ".gitattributes").write_bytes(GITATTRIBUTES.encode())
    (repo / ".gitignore").write_bytes(b".tmp/\nruns/\n")
    for rel, data in {
        "tasks/STATUS.md": b"# status\n",
        "src/fix.py": b"x = 1\n",
        "docs/a.md": b"a\n",
        "assets/sample.png": b"\x89PNG\r\n\x1a\n\x00\x00\r\n",
        "frontend/app.js": b"let a = 1;\n",
        ".tmp/tracked.txt": b"tracked under .tmp\n",
    }.items():
        path = repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    git(repo, "add", "-A")
    git(repo, "add", "-f", ".tmp/tracked.txt")
    git(repo, "commit", "-q", "-m", "fixture")
    (repo / ".tmp" / "worktrees").mkdir(parents=True)
    git(repo, "worktree", "add", "-q", str(repo / ".tmp" / "worktrees" / "wt1"), "-b", "wt1")
    (repo / ".tmp" / "scratch").mkdir()
    (repo / "runs").mkdir()
    link = repo / ".tmp" / "junction_to_root"
    identity = link.lstat() if make_link(link, repo, record=False) else None
    try:
        yield repo
    finally:
        if identity is not None:
            _remove_link(link, identity)
