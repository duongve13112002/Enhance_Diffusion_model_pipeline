"""Owner-side purge of host-unreadable Codex sandbox scratch (task r3-cxpurge; pre-mortem classes in the task file).

CPU only. The scanner, selection and orchestration use injected scandir/lstat/runner doubles (labelled); the sandbox
program `PURGE_SOURCE` runs for real under this interpreter on a tmp tree (no Codex, no sandbox, no ACL change).
"""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from conftest import make_link as conftest_make_link
from hypothesis import given
from hypothesis import strategies as st
from test_cli_worker_codex import World, cb, cw, identified_dict

cp = cb.purge_module()


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> World:
    return World(tmp_path, monkeypatch)


LINKS: list[Path] = []


def make_link(link: Path, target: Path) -> None:
    """conftest.make_link, registered so teardown removes the link itself and never recurses through it."""
    assert conftest_make_link(link, target, record=False), f"could not create link {link}"
    LINKS.append(link)


@pytest.fixture(autouse=True)
def link_safe_teardown() -> Any:
    yield
    while LINKS:
        link = LINKS.pop()
        if os.path.isjunction(link):
            os.rmdir(link)  # removes the junction entry only
        elif link.is_symlink():
            link.unlink()


SETTINGS = json.loads((Path(cw.__file__).parent / "codex_profiles.json").read_text("utf-8"))[
    "runtime"
]["purge"]


# ---- profile block ----------------------------------------------------------------------------------------------


def test_committed_purge_block_validates_and_non_default_values_are_kept() -> None:
    assert cp.validate(SETTINGS) == SETTINGS
    other = {
        **SETTINGS,
        "enabled": False,
        "timeout_seconds": 7,
        "scan_max_entries": 9,
        "max_candidates": 2,
    }
    assert cp.validate({**other, "manifest_dir": "x/y"}) == {**other, "manifest_dir": "x/y"}


@pytest.mark.parametrize(
    "change",
    [
        {"enabled": 1},
        {"timeout_seconds": 0},
        {"scan_max_entries": True},
        {"max_candidates": "3"},
        {"manifest_dir": "../out"},
        {"manifest_dir": "C:/abs"},
        {"manifest_dir": "a\\b"},
        {"manifest_dir": "a./b"},
        {"extra": 1},
    ],
)
def test_invalid_purge_values_are_refused(change: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        cp.validate({**SETTINGS, **change})


@pytest.mark.parametrize("key", cp.KEYS)
def test_a_missing_purge_key_is_refused(key: str) -> None:
    with pytest.raises(ValueError, match="requires exactly"):
        cp.validate({k: v for k, v in SETTINGS.items() if k != key})


# ---- names (class 3) --------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "name",
    [
        "",
        ".",
        "..",
        "a/b",
        "a\\b",
        "C:",
        "x:stream",
        "x.",
        "x ",
        "NUL",
        "con.txt",
        "COM1",
        "lpt9.log",
        "a\x00",
        "?",
    ],
)
def test_hostile_names_are_refused(name: str) -> None:
    assert cp.name_problem(name) is not None


@given(st.text(min_size=1, max_size=40))
def test_property_an_accepted_name_is_one_strict_child_component(name: str) -> None:
    tmp = Path("D:/w/.tmp") if os.name == "nt" else Path("/w/.tmp")
    if cp.name_problem(name) is None:
        child = tmp / name
        assert child.parent == tmp and child.name == name and len(Path(name).parts) == 1
        assert name.split(".")[0].upper() not in cp.RESERVED


# ---- scanner with doubles (classes 1, 2, 13, 14, limits) -------------------------------------------------------


class Tree:
    """Test double: a fake directory tree. `deny` paths raise PermissionError on scandir; `links` are reparse."""

    def __init__(
        self, root: Path, dirs: list[str], deny: set[str], links: set[str] = frozenset()
    ) -> None:  # type: ignore[assignment]
        self.root, self.deny, self.links = root, set(deny), set(links)
        self.dirs = {"", *dirs}

    def rel(self, path: Path) -> str:
        return Path(path).relative_to(self.root).as_posix() if Path(path) != self.root else ""

    def lstat(self, path: Path) -> os.stat_result:
        rel = self.rel(path) if Path(path).is_relative_to(self.root) else ""
        if Path(path).is_relative_to(self.root) and rel not in self.dirs:
            raise FileNotFoundError(path)
        attrs = stat.FILE_ATTRIBUTE_REPARSE_POINT if rel in self.links else 0
        return _Stat(sorted(self.dirs).index(rel) + 100, attrs)  # type: ignore[return-value]

    def scandir(self, path: Path) -> Any:
        rel = self.rel(path)
        if rel in self.deny:
            raise PermissionError(13, "denied", str(path))
        prefix = rel + "/" if rel else ""
        names = sorted(
            {d[len(prefix) :].split("/")[0] for d in self.dirs if d.startswith(prefix) and d != rel}
        )
        return _Listing([type("E", (), {"name": n})() for n in names if n])


class _Stat:
    def __init__(self, ino: int, attrs: int) -> None:
        self.st_mode, self.st_ino, self.st_dev, self.st_nlink, self.st_file_attributes = (
            stat.S_IFDIR,
            ino,
            7,
            1,
            attrs,
        )


class _Listing(list):  # type: ignore[type-arg]
    def __enter__(self) -> _Listing:
        return self

    def __exit__(self, *args: object) -> None:
        return None


def tree(
    tmp_path: Path, dirs: list[str], deny: set[str], links: frozenset[str] = frozenset()
) -> tuple[Path, Tree]:
    cwd = tmp_path / "wt"
    cwd.mkdir()
    fake = Tree(cwd, [".tmp", *dirs], deny, links)
    real_lstat = os.lstat

    def lstat(path: Path) -> Any:
        return fake.lstat(path) if Path(path).is_relative_to(cwd) else real_lstat(path)

    fake.lstat_all = lstat  # type: ignore[attr-defined]
    return cwd, fake


def run_scan(cwd: Path, fake: Tree, limit: int = 100) -> list[Any]:
    return list(cp.scan(cwd, limit, fake.scandir, fake.lstat_all))  # type: ignore[attr-defined]


def test_scan_lists_only_top_most_unreadable_entries(tmp_path: Path) -> None:
    cwd, fake = tree(
        tmp_path,
        [".tmp/a", ".tmp/a/pytest", ".tmp/a/pytest/x", ".tmp/b", ".tmp/b/c"],
        {".tmp/a/pytest", ".tmp/b/c"},
    )
    assert [c.parts for c in run_scan(cwd, fake)] == [("a", "pytest"), ("b", "c")]


def test_scan_never_enters_or_lists_a_link(tmp_path: Path) -> None:
    cwd, fake = tree(
        tmp_path, [".tmp/j", ".tmp/j/secret"], {".tmp/j", ".tmp/j/secret"}, links={".tmp/j"}
    )
    assert run_scan(cwd, fake) == []


@pytest.mark.parametrize("linked", [".tmp", ""])
def test_a_reparse_point_at_tmp_or_the_worktree_refuses(tmp_path: Path, linked: str) -> None:
    cwd, fake = tree(tmp_path, [".tmp/a"], {".tmp/a"}, links={linked})
    with pytest.raises(cp.PurgeRefusedError, match="reparse"):
        run_scan(cwd, fake)


def test_scan_without_tmp_is_empty_and_unreadable_tmp_refuses(tmp_path: Path) -> None:
    cwd = tmp_path / "wt"
    cwd.mkdir()
    assert cp.scan(cwd, 10) == []
    (tmp_path / "x").mkdir()
    cwd2, fake = tree(tmp_path / "x", [], {".tmp"})
    with pytest.raises(cp.PurgeRefusedError, match="itself is unreadable"):
        run_scan(cwd2, fake)


def test_scan_entry_limit_refuses(tmp_path: Path) -> None:
    cwd, fake = tree(tmp_path, [f".tmp/d{i}" for i in range(5)], set())
    with pytest.raises(cp.PurgeRefusedError, match="scan_max_entries=3"):
        run_scan(cwd, fake, 3)


# ---- selection (classes 9, 10, limits) --------------------------------------------------------------------------


def cand(*parts: str) -> Any:
    return cp.Candidate(parts, 1, 2)


@pytest.mark.parametrize(
    "parts",
    [("codex-run",), ("CODEX-RUN",), ("codex-run", "w1-abc")],
)
def test_launcher_scratch_root_ancestors_and_worker_dirs_are_never_selected(
    tmp_path: Path, parts: tuple[str, ...]
) -> None:
    with pytest.raises(cp.PurgeRefusedError, match="markers"):
        cp.select([cand(*parts)], tmp_path, tmp_path / ".tmp" / "codex-run", [], 10)


def test_entries_inside_a_worker_scratch_are_selectable(tmp_path: Path) -> None:
    item = cand("codex-run", "w1-abc", "tmp", "pytest-of-x")
    assert cp.select([item], tmp_path, tmp_path / ".tmp" / "codex-run", [], 10) == [item]


def test_a_tracked_path_below_a_candidate_refuses(tmp_path: Path) -> None:
    with pytest.raises(cp.PurgeRefusedError, match="tracked"):
        cp.select(
            [cand("Task", "pytest")],
            tmp_path,
            tmp_path / ".tmp/codex-run",
            [".tmp/task/pytest/keep.md"],
            10,
        )


def test_max_candidates_and_unsafe_names_refuse(tmp_path: Path) -> None:
    with pytest.raises(cp.PurgeRefusedError, match="max_candidates=1"):
        cp.select([cand("a"), cand("b")], tmp_path, tmp_path / ".tmp/r", [], 1)
    with pytest.raises(cp.PurgeRefusedError, match="unsafe"):
        cp.select([cand("a", "..")], tmp_path, tmp_path / ".tmp/r", [], 5)


# ---- orchestration with a runner double (classes 11, 16, 17, 22, 24) -------------------------------------------


class Run:
    """Test double for the sandbox runner: optionally 'deletes' the fake denied entries."""

    def __init__(
        self,
        fake: Tree,
        delete: bool = True,
        rc: int = 0,
        ok: bool = True,
        exc: Exception | None = None,
    ) -> None:
        self.fake, self.delete, self.rc, self.ok, self.exc, self.argv = (
            fake,
            delete,
            rc,
            ok,
            exc,
            None,
        )
        self.manifest_seen = False

    def __call__(self, argv: list[str], **kwargs: Any) -> Any:
        self.argv = argv
        self.manifest_seen = any((self.fake.root.parent / "m").glob("*.json"))
        assert kwargs["timeout"] == SETTINGS["timeout_seconds"]
        if self.exc:
            raise self.exc
        if self.delete:
            for rel in list(self.fake.deny):
                self.fake.dirs = {
                    d for d in self.fake.dirs if d != rel and not d.startswith(rel + "/")
                }
                self.fake.deny.discard(rel)
        report: Any = {"ok": self.ok, "files": 1, "dirs": 1, "manifest": [], "error": None}
        if self.ok is None:
            report = []  # valid JSON, not an object
        return subprocess.CompletedProcess(argv, self.rc, json.dumps(report), "")


def purge(
    cwd: Path, fake: Tree, runner: Run, lease: str | None = None, **settings: Any
) -> dict[str, Any]:
    result: dict[str, Any] = cp.run_purge(
        cwd=cwd,
        root=cwd.parent,
        scratch_root=cwd / ".tmp/codex-run",
        settings={**SETTINGS, "manifest_dir": "m", **settings},
        prefix=["codex", "sandbox", "-C", str(cwd), "-P", "p"],
        interpreter=lambda: Path("python"),
        tracked=lambda: [],
        runner=runner,
        env=dict,
        lease_check=lambda: lease,
        stem="t",
        scandir=fake.scandir,
        lstat=fake.lstat_all,  # type: ignore[attr-defined]
    )
    return result


def test_purge_succeeds_only_after_the_rescan_is_clean_and_passes_source_inline(
    tmp_path: Path,
) -> None:
    cwd, fake = tree(tmp_path, [".tmp/t", ".tmp/t/pytest"], {".tmp/t/pytest"})
    runner = Run(fake)
    assert purge(cwd, fake, runner)["candidates"] == 1
    assert runner.manifest_seen  # written before the sandbox ran (class 22)
    index = runner.argv.index("-c")
    assert runner.argv[index + 1] == cp.PURGE_SOURCE and not any(
        a.endswith(".py") for a in runner.argv
    )
    spec = json.loads(runner.argv[-1])
    assert spec["entries"][0]["parts"] == ["t", "pytest"] and len(spec["entries"][0]["id"]) == 2
    assert json.loads((tmp_path / "m" / "t.result.json").read_text("utf-8"))["sandbox"]["rc"] == 0


@pytest.mark.parametrize(
    ("runner_args", "match"),
    [
        ({"delete": False}, "1 unreadable entries remain"),  # exit 0, nothing removed (class 16)
        ({"rc": 4}, "rc=4"),  # partial (class 15)
        ({"ok": False}, "not proven"),
        ({"exc": subprocess.TimeoutExpired("codex", 1)}, "TimeoutExpired"),  # class 17
    ],
)
def test_purge_without_proof_refuses(
    tmp_path: Path, runner_args: dict[str, Any], match: str
) -> None:
    cwd, fake = tree(tmp_path, [".tmp/t", ".tmp/t/pytest"], {".tmp/t/pytest"})
    with pytest.raises(cp.PurgeRefusedError, match=match):
        purge(cwd, fake, Run(fake, **runner_args))


def test_no_lease_means_no_sandbox_run_and_clean_tree_needs_no_lease(tmp_path: Path) -> None:
    cwd, fake = tree(tmp_path, [".tmp/t", ".tmp/t/pytest"], {".tmp/t/pytest"})
    runner = Run(fake)
    with pytest.raises(cp.PurgeRefusedError, match="lease is not held"):
        purge(cwd, fake, runner, lease="the worktree lease is not held")
    assert runner.argv is None
    (tmp_path / "c").mkdir()
    cwd2, clean = tree(tmp_path / "c", [".tmp/t"], set())
    assert purge(cwd2, clean, Run(clean), lease="never asked") == {"candidates": 0}


def test_manifest_write_failure_means_no_sandbox_run(tmp_path: Path) -> None:
    cwd, fake = tree(tmp_path, [".tmp/t", ".tmp/t/pytest"], {".tmp/t/pytest"})
    (tmp_path / "m").write_text("not a directory", encoding="utf-8")
    runner = Run(fake)
    with pytest.raises(OSError):
        purge(cwd, fake, runner)
    assert runner.argv is None


def test_second_purge_is_idempotent(tmp_path: Path) -> None:
    cwd, fake = tree(tmp_path, [".tmp/t", ".tmp/t/pytest"], {".tmp/t/pytest"})
    purge(cwd, fake, Run(fake))
    assert purge(cwd, fake, Run(fake)) == {"candidates": 0}  # class 14


# ---- the real sandbox program on a real tree (classes 1, 3, 6, 7, 13) -------------------------------------------


def program(
    cwd: Path,
    entries: list[dict[str, Any]],
    max_entries: int = 1000,
) -> tuple[int, dict[str, Any]]:
    ids = cp.anchors(cwd)
    spec = {
        "cwd": str(cwd),
        "cwd_id": ids["cwd"],
        "tmp_id": ids["tmp"],
        "max_entries": max_entries,
        "entries": entries,
    }
    done = subprocess.run(
        [sys.executable, "-I", "-S", "-c", cp.PURGE_SOURCE, json.dumps(spec)],
        capture_output=True, text=True, timeout=60, check=False,
    )  # fmt: skip
    return done.returncode, json.loads(done.stdout)


def entry(path: Path, *parts: str) -> dict[str, Any]:
    info = os.lstat(path)
    return {"parts": list(parts), "id": [info.st_dev, info.st_ino]}


def scratch(tmp_path: Path) -> tuple[Path, Path]:
    cwd = tmp_path / "wt"
    target = cwd / ".tmp" / "task" / "pytest"
    (target / "sub").mkdir(parents=True)
    (target / "sub" / "f.txt").write_text("x", encoding="utf-8")
    ro = target / "ro.txt"
    ro.write_text("y", encoding="utf-8")
    ro.chmod(stat.S_IREAD)
    return cwd, target


def run_in_process(
    cwd: Path,
    target: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    **namespace: Any,
) -> tuple[int, dict[str, Any]]:
    candidate = entry(target, "task", "pytest")
    ids = cp.anchors(cwd)
    spec = {
        "cwd": str(cwd),
        "cwd_id": ids["cwd"],
        "tmp_id": ids["tmp"],
        "entries": [candidate],
        "max_entries": 100,
    }
    monkeypatch.setattr(sys, "argv", ["-c", json.dumps(spec)])
    with pytest.raises(SystemExit) as stop:
        exec(compile(cp.PURGE_SOURCE, "purge", "exec"), namespace)
    return stop.value.code, json.loads(capsys.readouterr().out)


MOUNT_POINT_TAG = 0xA0000003
SYMLINK_TAG = 0xA000000C
CLOUD_TAG = 0x9000001A


def windows_reparse_constants(patch: pytest.MonkeyPatch) -> None:
    # The CPython stat extension exposes these tag constants on Windows.
    patch.setattr(stat, "IO_REPARSE_TAG_MOUNT_POINT", MOUNT_POINT_TAG, raising=False)
    patch.setattr(stat, "IO_REPARSE_TAG_SYMLINK", SYMLINK_TAG, raising=False)


def fake_reparse_stat(tag: int, directory: bool = True) -> SimpleNamespace:
    attrs = stat.FILE_ATTRIBUTE_REPARSE_POINT
    if directory:
        attrs |= stat.FILE_ATTRIBUTE_DIRECTORY
    mode = stat.S_IFDIR if directory else stat.S_IFREG
    return SimpleNamespace(st_mode=mode, st_file_attributes=attrs, st_reparse_tag=tag)


def sandbox_kind(info: SimpleNamespace) -> str:
    namespace: dict[str, Any] = {}
    definitions, separator, _ = cp.PURGE_SOURCE.partition("\ntry:\n")
    assert separator
    exec(compile(definitions, "purge classifier", "exec"), namespace)
    return namespace["kind"](info)


@given(tag=st.integers(min_value=0, max_value=0xFFFFFFFF), directory=st.booleans())
def test_kind_refuses_every_foreign_reparse_tag(tag: int, directory: bool) -> None:
    with pytest.MonkeyPatch.context() as patch:
        windows_reparse_constants(patch)
        if tag not in {MOUNT_POINT_TAG, SYMLINK_TAG}:
            assert sandbox_kind(fake_reparse_stat(tag, directory)) == "unsupported reparse point"


@pytest.mark.parametrize(
    ("tag", "directory", "expected"),
    [
        (MOUNT_POINT_TAG, True, "junction"),
        (MOUNT_POINT_TAG, False, "unsupported reparse point"),
        (SYMLINK_TAG, True, "dir symlink"),
        (SYMLINK_TAG, False, "symlink"),
        (CLOUD_TAG, False, "unsupported reparse point"),
        (0x8000001B, False, "unsupported reparse point"),  # AppExecLink
        (0xA000001D, True, "unsupported reparse point"),  # LX symlink
    ],
)
def test_kind_checks_windows_tag_and_directory_flag(
    monkeypatch: pytest.MonkeyPatch, tag: int, directory: bool, expected: str
) -> None:
    windows_reparse_constants(monkeypatch)
    assert sandbox_kind(fake_reparse_stat(tag, directory)) == expected


@pytest.mark.parametrize(
    ("mode", "expected"),
    [
        (stat.S_IFLNK, "symlink"),
        (stat.S_IFDIR, "dir"),
        (stat.S_IFREG, "file"),
        (stat.S_IFIFO, "special file"),
        (stat.S_IFSOCK, "special file"),
        (stat.S_IFCHR, "special file"),
        (stat.S_IFBLK, "special file"),
    ],
)
def test_kind_checks_mode_without_reparse_metadata(mode: int, expected: str) -> None:
    assert sandbox_kind(SimpleNamespace(st_mode=mode)) == expected


def test_program_refuses_a_foreign_windows_direntry_tag_before_lstat(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    cwd, target = scratch(tmp_path)
    victim = target / "sub" / "f.txt"
    victim_path, parent_path = str(victim), str(victim.parent)
    real_scandir = os.scandir
    seen = []

    def direntry_stat(*, follow_symlinks: bool) -> SimpleNamespace:
        seen.append(follow_symlinks)
        assert not follow_symlinks
        return fake_reparse_stat(CLOUD_TAG, directory=False)

    def scandir(path: str) -> Any:
        """Labelled DirEntry double: enumeration exposes a tag hidden from lstat."""
        if path == parent_path:
            entry_double = SimpleNamespace(path=victim_path, stat=direntry_stat)
            return nullcontext(iter([entry_double]))
        return real_scandir(path)

    assert stat.S_ISREG(victim.lstat().st_mode)
    with monkeypatch.context() as patch:
        windows_reparse_constants(patch)
        patch.setattr(os, "name", "nt")
        patch.setattr(os, "scandir", scandir)
        code, out = run_in_process(cwd, target, patch, capsys)
    assert (code, out["ok"]) == (cp.EXIT_REFUSED, False), out
    assert out["error"] == f"refused: unsupported reparse point: {victim}"
    assert seen == [False] and out["files"] == out["dirs"] == 0
    assert victim.read_text(encoding="utf-8") == "x"


def test_program_deletes_a_plain_tree_including_read_only_files(tmp_path: Path) -> None:
    cwd, target = scratch(tmp_path)
    code, out = program(cwd, [entry(target, "task", "pytest")])
    assert (code, out["ok"], out["files"], out["dirs"]) == (0, True, 2, 2)
    assert not target.exists() and (cwd / ".tmp" / "task").is_dir()
    assert sorted(m[0].replace("\\", "/") for m in out["manifest"]) == [
        "task/pytest/ro.txt",
        "task/pytest/sub/f.txt",
    ]


def test_program_refuses_a_swapped_identity_and_deletes_nothing(tmp_path: Path) -> None:
    cwd, target = scratch(tmp_path)
    wrong = entry(target, "task", "pytest")
    wrong["id"][1] += 1
    code, out = program(cwd, [wrong])
    assert (
        code == cp.EXIT_REFUSED
        and "identity changed" in out["error"]
        and (target / "sub" / "f.txt").exists()
    )


def test_program_refuses_a_hard_link_and_deletes_nothing(tmp_path: Path) -> None:
    cwd, target = scratch(tmp_path)
    outside = tmp_path / "tracked.txt"
    outside.write_text("keep", encoding="utf-8")
    alias = target / "sub" / "alias.txt"
    os.link(outside, alias)
    try:
        code, out = program(cwd, [entry(target, "task", "pytest")])
        assert code == cp.EXIT_REFUSED and "hard link" in out["error"]
        assert outside.read_text("utf-8") == "keep" and (target / "sub" / "f.txt").exists()
    finally:
        alias.unlink(missing_ok=True)


def test_program_rechecks_hard_link_count_between_passes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    cwd, target = scratch(tmp_path)
    victim = target / "sub" / "f.txt"
    alias = tmp_path / "alias.txt"
    original = victim.lstat()

    def link_after_inventory(nodes: list[Any]) -> Any:
        """Labelled pass-boundary double: add a real second name to the inventoried inode."""
        assert original.st_nlink == 1
        os.link(victim, alias)
        assert os.path.samestat(original, alias.lstat()) and victim.lstat().st_nlink == 2
        return reversed(nodes)

    try:
        code, out = run_in_process(cwd, target, monkeypatch, capsys, reversed=link_after_inventory)
        assert (code, out["ok"]) == (cp.EXIT_PARTIAL, False), out
        assert f"{victim}: Refuse" in out["error"]
        assert os.path.samefile(victim, alias)
        assert victim.read_text(encoding="utf-8") == alias.read_text(encoding="utf-8") == "x"
    finally:
        alias.unlink(missing_ok=True)


def test_program_rechecks_link_kind_with_the_same_identity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    cwd, target = scratch(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    sentinel = outside / "keep.txt"
    sentinel.write_text("keep", encoding="utf-8")
    link = target / "sub" / "alias"
    make_link(link, outside)
    link_path = str(link)
    real_lstat, real_unlink = os.lstat, os.unlink
    original = link.lstat()
    removal_attempts = []

    def swapped_kind(path: str) -> Any:
        if path == link_path:
            return SimpleNamespace(
                st_dev=original.st_dev,
                st_ino=original.st_ino,
                st_nlink=original.st_nlink,
                st_mode=stat.S_IFREG,
            )
        return real_lstat(path)

    def watch_unlink(path: str) -> None:
        if path == link_path:
            removal_attempts.append(path)
            raise PermissionError("test double prevents removal after a kind mismatch")
        real_unlink(path)

    with monkeypatch.context() as patch:

        def change_kind_after_inventory(nodes: list[Any]) -> Any:
            """Labelled pass-boundary double: report a regular file at the bound identity."""
            patch.setattr(os, "lstat", swapped_kind)
            patch.setattr(os, "unlink", watch_unlink)
            return reversed(nodes)

        code, out = run_in_process(cwd, target, patch, capsys, reversed=change_kind_after_inventory)
    assert (code, out["ok"]) == (cp.EXIT_PARTIAL, False), out
    assert f"{link}: Refuse" in out["error"] and not removal_attempts
    assert os.path.samestat(original, link.lstat())
    assert sentinel.read_text(encoding="utf-8") == "keep"


def test_program_removes_a_nested_directory_link_without_entering_it(tmp_path: Path) -> None:
    cwd, target = scratch(tmp_path)
    outside = tmp_path / "evidence"
    outside.mkdir()
    (outside / "keep.txt").write_text("k", encoding="utf-8")
    make_link(target / "sub" / "j", outside)
    code, out = program(cwd, [entry(target, "task", "pytest")])
    assert (code, out["ok"]) == (cp.EXIT_OK, True), out["error"]
    assert not os.path.lexists(target)
    assert (outside / "keep.txt").read_text(encoding="utf-8") == "k"
    assert len(out["manifest"]) == 2


@pytest.mark.parametrize("max_entries", [4, 5])
def test_inner_link_consumes_one_inventory_entry(tmp_path: Path, max_entries: int) -> None:
    cwd, target = scratch(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    sentinel = outside / "keep.txt"
    sentinel.write_text("keep", encoding="utf-8")
    make_link(target / "sub" / "alias", outside)
    code, out = program(cwd, [entry(target, "task", "pytest")], max_entries)
    if max_entries == 4:
        assert code == cp.EXIT_REFUSED and "max_entries" in out["error"]
        assert (target / "sub" / "f.txt").read_text(encoding="utf-8") == "x"
    else:
        assert code == cp.EXIT_OK and not os.path.lexists(target)
    assert sentinel.read_text(encoding="utf-8") == "keep"


@pytest.mark.parametrize("dangling", [False, True], ids=["file", "dangling"])
def test_program_unlinks_a_nested_file_symlink(tmp_path: Path, dangling: bool) -> None:
    cwd, target = scratch(tmp_path)
    outside = tmp_path / "outside.txt"
    if not dangling:
        outside.write_text("keep", encoding="utf-8")
    link = target / "alias"
    try:
        link.symlink_to(outside)
    except OSError as exc:
        if os.name == "nt" and exc.winerror == 1314:
            pytest.skip("Windows file symlinks require Developer Mode or symlink privilege")
        raise
    LINKS.append(link)
    code, out = program(cwd, [entry(target, "task", "pytest")])
    assert (code, out["ok"]) == (cp.EXIT_OK, True), out["error"]
    assert not os.path.lexists(target)
    if not dangling:
        assert outside.read_text(encoding="utf-8") == "keep"
    else:
        assert not os.path.lexists(outside)


def test_program_refuses_a_candidate_root_link(tmp_path: Path) -> None:
    cwd, target = scratch(tmp_path)
    link = target.with_name("alias")
    make_link(link, target)
    code, out = program(cwd, [entry(link, "task", "alias")])
    assert code == cp.EXIT_REFUSED and "link" in out["error"]
    assert os.path.lexists(link) and (target / "sub" / "f.txt").read_text(encoding="utf-8") == "x"


@pytest.mark.parametrize("replacement", ["link", "directory", "parent-link"])
def test_program_refuses_link_swaps_between_passes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    replacement: str,
) -> None:
    cwd, target = scratch(tmp_path)
    outside = tmp_path / "outside"
    other = tmp_path / "other"
    for path in (outside, other):
        path.mkdir()
        (path / "keep.txt").write_text(path.name, encoding="utf-8")
    link = target / "sub" / "alias"
    make_link(link, outside)
    saved = tmp_path / "original"
    replacement_link = tmp_path / "replacement"
    if replacement == "link":
        make_link(replacement_link, other)
    swapped = link.parent if replacement == "parent-link" else link
    ids = cp.anchors(cwd)
    monkeypatch.setattr(sys, "argv", ["-c", cp.spec(cwd, ids, [cp.Candidate(
        ("task", "pytest"), target.stat().st_dev, target.stat().st_ino,
    )], 1000)])  # fmt: skip

    def replace_before_deletion(nodes: list[Any]) -> Any:
        """Labelled pass-boundary double: real namespace changes, before the first removal."""
        swapped.rename(saved)
        if replacement == "directory":
            swapped.mkdir()
            (swapped / "keep.txt").write_text("replacement", encoding="utf-8")
        elif replacement == "parent-link":
            make_link(swapped, saved)
        else:
            replacement_link.rename(swapped)
            LINKS.append(swapped)
        LINKS.append(saved / link.name if replacement == "parent-link" else saved)
        return reversed(nodes)

    with pytest.raises(SystemExit) as stop:
        exec(compile(cp.PURGE_SOURCE, "purge", "exec"), {"reversed": replace_before_deletion})
    out = json.loads(capsys.readouterr().out)
    assert stop.value.code == cp.EXIT_PARTIAL, out
    assert os.path.lexists(swapped) and out["ok"] is False
    for path in (outside, other):
        assert (path / "keep.txt").read_text(encoding="utf-8") == path.name
    if replacement == "directory":
        assert (swapped / "keep.txt").read_text(encoding="utf-8") == "replacement"
    if replacement == "parent-link":
        assert (saved / "f.txt").read_text(encoding="utf-8") == "x"


def test_program_refuses_a_link_component_on_the_way_to_the_entry(tmp_path: Path) -> None:
    cwd, target = scratch(tmp_path)
    via = cwd / ".tmp" / "via"
    make_link(via, cwd / ".tmp" / "task")
    code, out = program(cwd, [entry(target, "via", "pytest")])
    assert code == cp.EXIT_REFUSED and target.exists()
    assert out["error"] == f"refused: link, reparse point or changed node type: {via}"


@pytest.mark.parametrize("parts", [[".."], ["task", ".."], ["NUL"], ["a:b"], ["x."], []])
def test_program_refuses_unsafe_names(tmp_path: Path, parts: list[str]) -> None:
    cwd, target = scratch(tmp_path)
    code, _out = program(cwd, [{"parts": parts, "id": [0, 0]}])
    assert code == cp.EXIT_REFUSED and target.exists()


# ---- backend wiring (classes 11, 18, 19, 21, 23, 25) -------------------------------------------------------------


def test_purge_is_a_no_op_off_windows_and_when_disabled(world: Any) -> None:
    worker = identified_dict(world)
    assert cb.purge_unreadable(worker, world.root, {}, runner=_never, platform="linux") == {
        "candidates": 0,
        "skipped": "platform",
    }
    worker["codex"]["purge"] = {**SETTINGS, "enabled": False}
    assert (
        cb.purge_unreadable(worker, world.root, {}, runner=_never, platform="win32")["skipped"]
        == "disabled"
    )


def test_a_legacy_row_deletes_nothing_and_an_invalid_setting_is_refused(world: Any) -> None:
    worker = identified_dict(world)
    worker["codex"]["purge"] = {**SETTINGS, "timeout_seconds": 0}
    with pytest.raises(cp.PurgeRefusedError, match="no valid purge settings"):
        cb.purge_unreadable(worker, world.root, {}, runner=_never, platform="win32")
    del worker["codex"]["purge"]
    result = cb.purge_unreadable(worker, world.root, {}, runner=_never, platform="win32")
    assert result["skipped"] == "row predates runtime.purge"


def _never(*args: Any, **kwargs: Any) -> Any:
    raise AssertionError("runner must not be called")


def test_backend_binds_the_job_profile_identity_and_lease(
    world: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    worker = identified_dict(world)
    seen: dict[str, Any] = {}
    monkeypatch.setattr(cp, "run_purge", lambda **kw: seen.update(kw) or {"candidates": 0})
    cb.purge_unreadable(worker, world.root, {}, runner=_never, platform="win32", owner_pid=4242)
    assert seen["prefix"] == cb.sandbox_prefix(worker["codex"], Path(worker["cwd"]))  # class 23
    assert seen["settings"] == SETTINGS
    assert "lease is not held" in seen["lease_check"]()  # no lease file exists (class 11)
    monkeypatch.setattr(cb.acl_module(), "lease_target", lambda *a: Path("x"))
    monkeypatch.setattr(cb.acl_module(), "retained_lease_owner", lambda target: "4242")
    assert seen["lease_check"]() is None
    monkeypatch.setattr(cw.sibling("owned_process_tree"), "pending_for", lambda cwd: True)
    assert "pending" in seen["lease_check"]()  # class 12
    monkeypatch.setattr(
        cb, "executable_identity", lambda cx: (_ for _ in ()).throw(ValueError("changed"))
    )
    with pytest.raises(ValueError, match="changed"):  # class 18: identity before the run
        seen["runner"](
            [*worker["codex"]["command"], *seen["prefix"][len(worker["codex"]["command"]) :], "py"]
        )


def test_startup_check_purges_before_the_first_acl_check(
    world: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    worker = identified_dict(world)
    order: list[str] = []

    def refused(*args: Any, **kwargs: Any) -> Any:
        order.append("purge")
        raise cp.PurgeRefusedError("kept")

    monkeypatch.setattr(cb, "purge_unreadable", refused)
    monkeypatch.setattr(cb, "acl_check", lambda w: order.append("acl"))
    with pytest.raises(SystemExit, match="unreadable scratch not purged: kept"):
        cb.startup_check(worker, world.root, {}, runner=_never)
    assert order == ["purge"]


def test_startup_check_refuses_a_planted_check_link(
    world: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    worker = identified_dict(world)
    monkeypatch.setattr(cb, "purge_unreadable", lambda *a, **k: {"candidates": 0})
    scratch = cb.prepare_scratch(worker["codex"], Path(worker["cwd"]))
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    make_link(scratch / "check", elsewhere)
    with pytest.raises(SystemExit, match="is a link"):
        cb.startup_check(worker, world.root, {}, runner=_never)
    assert list(elsewhere.iterdir()) == []  # class 25


def test_turn_end_and_retire_purge_codex_rows(
    world: Any, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    calls: list[str] = []

    def recorder(worker: Any, root: Any, *args: Any, **kwargs: Any) -> Any:
        calls.append(worker.get("status", "gate"))
        if len(calls) == 2:
            raise cp.PurgeRefusedError("left")
        return {"candidates": 0}

    monkeypatch.setattr(cb, "purge_unreadable", recorder)
    assert world.start() == 0
    assert len(calls) == 2  # startup_check, then the turn end (refused: warning only)
    assert "unreadable scratch not purged: left" in capsys.readouterr().err
    assert world.run("retire", "--name", "w1") == 0
    assert calls[-1] == "retired" and len(calls) == 3


def test_agy_scratch_cleanup_never_purges(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    agy = cw.sibling("agy_backend")
    monkeypatch.setattr(cb, "purge_unreadable", _never)
    monkeypatch.setattr(agy, "clean_scratch", lambda entry: None)
    monkeypatch.setattr(agy, "require_worker", lambda entry: {"scratch": str(tmp_path / "gone")})
    assert cw.native_scratch_leftovers({"backend": "agy"}) == []  # class 21


def test_recovery_purges_with_the_recorded_launcher_before_the_acl_check(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    acl = cw.sibling("worktree_acl")
    entry = {
        "backend": "codex", "session_id": "s", "worktree_quarantined": True,
        "tree_recovered": {"launcher": [4321, 1.0], "platform": cw.PLATFORM, "session": "s", "lease": str(tmp_path / "l")},
    }  # fmt: skip
    monkeypatch.setattr(cw, "load", lambda: {"w1": entry})
    monkeypatch.setattr(cw, "native_binding", lambda e: (tmp_path, tmp_path / "wt", {}))
    monkeypatch.setattr(cw, "require_exclusive_worktree", lambda *a: None)
    monkeypatch.setattr(acl, "lease_target", lambda *a: tmp_path / "l")
    monkeypatch.setattr(acl, "retained_lease_owner", lambda t: "4321")
    order: list[Any] = []
    monkeypatch.setattr(acl, "check", lambda *a, **k: order.append("acl"))

    def refused(worker: Any, root: Any, **kwargs: Any) -> Any:
        order.append(kwargs["owner_pid"])
        raise cp.PurgeRefusedError("kept")

    monkeypatch.setattr(cb, "purge_unreadable", refused)
    assert cw.release_worktree("w1") == 1
    assert order == [4321]  # the ACL check never ran; the lease stays


# ---- fix round 1: one error contract, real production steps with a raising runner -------------------------------

REAL_PURGE = cb.purge_unreadable
CANDIDATE = cp.Candidate(("task", "pytest"), 1, 2)


class Raising:
    """Test double runner: every command (the git listing first) raises or returns the given result."""

    def __init__(self, error: BaseException | None = None, rc: int = 0, stdout: str = "") -> None:
        self.error, self.rc, self.stdout, self.calls = error, rc, stdout, []  # type: list[list[str]]

    def __call__(self, argv: list[str], **kwargs: Any) -> Any:
        self.calls.append(argv)
        if self.error is not None:
            raise self.error
        return subprocess.CompletedProcess(argv, self.rc, self.stdout, "")


def candidates_present(monkeypatch: pytest.MonkeyPatch, lease: str | None = None) -> None:
    """Test double: the scan reports one unreadable entry and the lease check passes (or names `lease`)."""
    monkeypatch.setattr(cp, "scan", lambda *a, **k: [CANDIDATE])
    monkeypatch.setattr(cp, "lease_problem", lambda *a, **k: lease)


@pytest.mark.parametrize(
    ("runner", "match"),
    [
        (Raising(subprocess.TimeoutExpired("git", 60)), "TimeoutExpired"),
        (
            Raising(ValueError("native process ownership failed")),
            "ValueError: native process ownership",
        ),
        (Raising(OSError(5, "denied")), "OSError"),
        (Raising(rc=1), r"tracked-file listing failed \(rc=1\)"),  # reviewer mutant A
        (Raising(stdout="README.md\0.tmp/task/pytest/keep.md\0"), "contains a tracked path"),
    ],
)
def test_every_purge_failure_is_one_typed_refusal(
    world: Any, monkeypatch: pytest.MonkeyPatch, runner: Raising, match: str
) -> None:
    candidates_present(monkeypatch)
    worker = identified_dict(world)
    with pytest.raises(cp.PurgeRefusedError, match=match):
        REAL_PURGE(worker, world.root, {}, runner, platform="win32")
    assert runner.calls and runner.calls[0][1:4] == ["-C", worker["cwd"], "ls-files"]


def test_a_stale_row_and_a_non_dict_report_are_typed_refusals(tmp_path: Path, world: Any) -> None:
    worker = identified_dict(world)
    worker["codex"]["deny"] = []  # require_worker raises StaleWorkerError (SystemExit)
    with pytest.raises(cp.PurgeRefusedError, match="StaleWorkerError"):
        REAL_PURGE(worker, world.root, {}, Raising(), platform="win32")
    cwd, fake = tree(tmp_path, [".tmp/t", ".tmp/t/pytest"], {".tmp/t/pytest"})
    with pytest.raises(cp.PurgeRefusedError, match="no JSON object report"):
        purge(cwd, fake, Run(fake, ok=None))  # type: ignore[arg-type]


def test_lease_naming_another_process_refuses() -> None:
    acl = type("Acl", (), {"lease_target": staticmethod(lambda *a: Path("l")),
                           "retained_lease_owner": staticmethod(lambda t: "999")})  # fmt: skip
    assert (
        cp.lease_problem(Path("w"), acl, Path("r"), {}, 4242)
        == "the worktree lease names another process"
    )
    assert cp.lease_problem(Path("w"), acl, Path("r"), {}, 999) is None  # reviewer mutant B


def test_startup_check_refuses_a_real_purge_failure_before_any_read(
    world: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    candidates_present(monkeypatch)
    monkeypatch.setattr(
        cb, "purge_unreadable", lambda *a, **k: REAL_PURGE(*a, platform="win32", **k)
    )
    runner = Raising(ValueError("ownership"))
    with pytest.raises(SystemExit, match="unreadable scratch not purged: ValueError: ownership"):
        cb.startup_check(identified_dict(world), world.root, {}, runner=runner)
    assert (
        len(runner.calls) == 1 and "ls-files" in runner.calls[0]
    )  # the git listing only, no sandbox read


def test_turn_end_failure_warns_and_records_the_turn(
    world: Any, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    seen: list[int] = []

    def staged(worker: Any, root: Any, *args: Any, **kwargs: Any) -> Any:
        seen.append(1)
        if len(seen) == 1:  # startup_check: nothing to purge
            return {"candidates": 0}
        candidates_present(monkeypatch)
        return REAL_PURGE(
            worker, root, {}, Raising(subprocess.TimeoutExpired("git", 1)), platform="win32"
        )

    monkeypatch.setattr(cb, "purge_unreadable", staged)
    assert world.start() == 0
    assert "unreadable scratch not purged: TimeoutExpired" in capsys.readouterr().err
    row = world.entry()
    assert row["status"] == "idle" and row["turns"] == 1  # never left busy


def test_retire_purges_outside_the_registry_lock_and_reports_failure(
    world: Any, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    monkeypatch.setattr(cb, "purge_unreadable", lambda *a, **k: {"candidates": 0})
    assert world.start() == 0
    depth = [0]
    enter, leave = cw.RegistryLock.__enter__, cw.RegistryLock.__exit__

    def entered(self: Any) -> Any:
        depth[0] += 1
        return enter(self)

    def left(self: Any, *exc: Any) -> Any:
        depth[0] -= 1
        return leave(self, *exc)

    monkeypatch.setattr(cw.RegistryLock, "__enter__", entered)
    monkeypatch.setattr(cw.RegistryLock, "__exit__", left)
    held: list[int] = []

    def retire_purge(worker: Any, root: Any, *args: Any, **kwargs: Any) -> Any:
        held.append(depth[0])
        candidates_present(monkeypatch)
        return REAL_PURGE(worker, root, {}, Raising(ValueError("identity")), platform="win32")

    monkeypatch.setattr(cb, "purge_unreadable", retire_purge)
    assert world.run("retire", "--name", "w1") == 1
    assert held == [0]  # reviewer finding B: never under the registry lock
    assert "unreadable scratch not purged: ValueError: identity" in capsys.readouterr().out
    assert world.entry()["status"] == "retired"


def test_recovery_blocks_on_a_real_purge_failure(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    acl = cw.sibling("worktree_acl")
    entry = {
        "backend": "codex", "session_id": "s", "worktree_quarantined": True, "codex": {"purge": SETTINGS},
        "tree_recovered": {"launcher": [4321, 1.0], "platform": cw.PLATFORM, "session": "s", "lease": str(tmp_path / "l")},
    }  # fmt: skip
    monkeypatch.setattr(cw, "load", lambda: {"w1": entry})
    monkeypatch.setattr(cw, "native_binding", lambda e: (tmp_path, tmp_path / "wt", {}))
    monkeypatch.setattr(cw, "require_exclusive_worktree", lambda *a: None)
    monkeypatch.setattr(acl, "lease_target", lambda *a: tmp_path / "l")
    monkeypatch.setattr(acl, "retained_lease_owner", lambda t: "4321")
    monkeypatch.setattr(acl, "check", _never)
    monkeypatch.setattr(
        cb,
        "purge_unreadable",
        lambda w, r, **k: REAL_PURGE(w, r, {}, Raising(), platform="win32", **k),
    )
    assert (
        cw.release_worktree("w1") == 1
    )  # the stale row refuses as PurgeRefusedError; the lease stays


def test_backend_env_keeps_temp_inside_the_worker_scratch(
    world: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    worker = identified_dict(world)
    seen: dict[str, Any] = {}
    monkeypatch.setattr(cp, "run_purge", lambda **kw: seen.update(kw) or {"candidates": 0})
    cb.purge_unreadable(worker, world.root, platform="win32")
    env = seen["env"]()
    scratch = Path(worker["codex"]["scratch"])
    assert all(Path(env[k]).is_relative_to(scratch) for k in ("TEMP", "TMP", "TMPDIR"))


@pytest.mark.parametrize(
    ("root", "expected"),
    [
        (".tmp/x/../codex-run", ("codex-run",)),
        pytest.param(
            ".TMP/codex-run",
            ("codex-run",),
            marks=pytest.mark.skipif(os.name != "nt", reason="NTFS case"),
        ),
        ("other", ()),
    ],
)
def test_launcher_root_is_compared_resolved(
    tmp_path: Path, root: str, expected: tuple[str, ...]
) -> None:
    (tmp_path / ".tmp").mkdir()
    got = cp.launcher_parts(tmp_path, tmp_path / root)
    assert tuple(p.casefold() for p in got) == expected


@pytest.mark.parametrize("root", ["..", ".", ".tmp"])
def test_launcher_root_outside_or_equal_refuses(tmp_path: Path, root: str) -> None:
    (tmp_path / ".tmp").mkdir()
    with pytest.raises(cp.PurgeRefusedError):
        cp.launcher_parts(tmp_path, tmp_path / root)


@pytest.mark.parametrize("name", ["COM0", "lpt0.txt", "COM¹", "LPT³.log"])
def test_zero_and_superscript_device_names_are_refused_on_both_sides(
    tmp_path: Path, name: str
) -> None:
    assert cp.name_problem(name) is not None
    cwd, target = scratch(tmp_path)
    code, out = program(cwd, [{"parts": [name], "id": [0, 0]}])
    # The name rule refuses, not only the identity binding (which would fail closed anyway).
    assert code == cp.EXIT_REFUSED and out["error"] == "refused: unsafe name" and target.exists()


def test_program_rechecks_identity_at_delete_time(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    """In-process run of PURGE_SOURCE: the file is swapped after the inventory (its third lstat), so pass 2
    must refuse it (reviewer mutant: pass 2 without the identity)."""
    cwd, target = scratch(tmp_path)
    victim = str(target / "sub" / "f.txt")
    real, count = os.lstat, [0]

    def swapped(path: Any) -> Any:
        info = real(path)
        if os.fspath(path) == victim:
            count[0] += 1
            if count[0] >= 3:
                extra = {"st_file_attributes": info.st_file_attributes} if os.name == "nt" else {}
                return os.stat_result((info.st_mode, info.st_ino + 1, *tuple(info)[2:]), extra)
        return info

    ids = cp.anchors(cwd)
    body = {"cwd": str(cwd), "cwd_id": ids["cwd"], "tmp_id": ids["tmp"], "max_entries": 100,
            "entries": [entry(target, "task", "pytest")]}  # fmt: skip
    monkeypatch.setattr(os, "lstat", swapped)
    monkeypatch.setattr(sys, "argv", ["-c", json.dumps(body)])
    with pytest.raises(SystemExit) as stop:
        exec(compile(cp.PURGE_SOURCE, "purge", "exec"), {"__name__": "__main__"})
    monkeypatch.setattr(os, "lstat", real)
    out = json.loads(capsys.readouterr().out)
    assert stop.value.code == cp.EXIT_PARTIAL and "f.txt" in out["error"] and Path(victim).exists()


def test_program_refuses_a_junction_above_the_worktree(tmp_path: Path) -> None:
    real_parent = tmp_path / "real"
    cwd_real, target = scratch(real_parent)
    make_link(tmp_path / "via", real_parent)
    cwd = tmp_path / "via" / cwd_real.name
    info_cwd, info_tmp = os.lstat(cwd), os.lstat(cwd / ".tmp")
    ids = {"cwd": [info_cwd.st_dev, info_cwd.st_ino], "tmp": [info_tmp.st_dev, info_tmp.st_ino]}
    body = {"cwd": str(cwd), "cwd_id": ids["cwd"], "tmp_id": ids["tmp"], "max_entries": 100,
            "entries": [entry(target, "task", "pytest")]}  # fmt: skip
    done = subprocess.run(
        [sys.executable, "-I", "-S", "-c", cp.PURGE_SOURCE, json.dumps(body)],
        capture_output=True, text=True, timeout=60, check=False,
    )  # fmt: skip
    assert (
        done.returncode == cp.EXIT_REFUSED and (target / "sub" / "f.txt").exists()
    )  # reviewer mutant C


def test_startup_check_refuses_a_hard_linked_check_leaf(
    world: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    worker = identified_dict(world)
    monkeypatch.setattr(cb, "purge_unreadable", lambda *a, **k: {"candidates": 0})
    check = cb.prepare_scratch(worker["codex"], Path(worker["cwd"])) / "check"
    check.mkdir()
    tracked = tmp_path / "tracked.md"
    tracked.write_text("keep", encoding="utf-8")
    os.link(tracked, check / "control.txt")
    with pytest.raises(SystemExit, match="not a plain file"):
        cb.startup_check(worker, world.root, {}, runner=_never)
    assert tracked.read_text("utf-8") == "keep"  # reviewer finding H
    (check / "control.txt").unlink()
    (check / "reader.py").write_text("old", encoding="utf-8")
    with pytest.raises(AssertionError, match="runner must not be called"):
        cb.startup_check(
            worker, world.root, {}, runner=_never
        )  # plain leftovers are replaced, then the read runs
    assert (check / "reader.py").read_text("utf-8") == cb.READER_SOURCE
