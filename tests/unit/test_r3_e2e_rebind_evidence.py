"""CPU tests for the evidence rebind helper (``scripts/r3_e2e/rebind_evidence.py``).

Tiny synthetic profiles and report files in a temporary project root; no model, GPU or network.
"""

from __future__ import annotations

import hashlib
import importlib.util
import sys
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "r3_e2e" / "rebind_evidence.py"


def _load() -> Any:
    name = "rebind_evidence"
    spec = importlib.util.spec_from_file_location(name, _SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


rb = _load()

_OLD = "runs/r2-final/old/flux2-service-concurrency.json"
_NEW = "runs/r3-gpu/new/flux2-service-concurrency.json"
_OTHER = "runs/r2-final/old/other.json"
_DIGEST_A = "a" * 64
_DIGEST_B = "b" * 64
_ZERO = "0" * 64


def _write_report(root: Path, relative: str, content: bytes = b'{"passed": true}') -> str:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return hashlib.sha256(content).hexdigest()


def _profile_a() -> str:
    return (
        "editor:\n"
        "  flux:\n"
        f"    concurrency_evidence_path: ./{_OLD}\n"
        f"    concurrency_evidence_sha256: {_DIGEST_A}\n"
        f"    capability_evidence_path: ./{_OTHER}\n"
        f'    capability_evidence_sha256: "{_DIGEST_B}"\n'
        "  output_directory: ./runs/r2-final/old/flux-http\n"
    )


def _profile_b() -> str:
    return (
        "listener:\n"
        f"  concurrency_evidence_path: {_OLD}\n"
        f"  concurrency_evidence_sha256: '{_ZERO}'  # Set after flux2-service-qualification.\n"
        "  output_directory: ./runs/r2-final/old/flux-http\n"
    )


def _project(tmp_path: Path) -> tuple[Path, str]:
    (tmp_path / "configs").mkdir()
    (tmp_path / "configs" / "a.yaml").write_bytes(_profile_a().encode())
    (tmp_path / "configs" / "b.yaml").write_bytes(_profile_b().encode())
    return tmp_path, _write_report(tmp_path, _NEW)


def test_rebinds_every_named_profile_and_keeps_unrelated_pairs(tmp_path: Path) -> None:
    root, digest = _project(tmp_path)
    report = rb.rebind_profiles(root, _OLD, _NEW, [("configs/a.yaml", 1), ("configs/b.yaml", 1)])
    a = (root / "configs" / "a.yaml").read_text(encoding="utf-8")
    b = (root / "configs" / "b.yaml").read_text(encoding="utf-8")
    assert f"concurrency_evidence_path: ./{_NEW}\n" in a
    assert f"concurrency_evidence_sha256: {digest}\n" in a
    assert f'capability_evidence_sha256: "{_DIGEST_B}"' in a and _OTHER in a
    # A placeholder digest keeps its quote style and loses the stale "set after" note.
    assert f"concurrency_evidence_sha256: '{digest}'\n" in b
    assert "Set after" not in b
    assert len(report) == 2 and all(digest in line for line in report)


def test_a_count_mismatch_in_any_profile_writes_nothing(tmp_path: Path) -> None:
    root, _ = _project(tmp_path)
    before = {n: (root / "configs" / n).read_bytes() for n in ("a.yaml", "b.yaml")}
    with pytest.raises(rb.RebindError, match=r"b.yaml: found 1 pair"):
        rb.rebind_profiles(root, _OLD, _NEW, [("configs/a.yaml", 1), ("configs/b.yaml", 2)])
    assert before == {n: (root / "configs" / n).read_bytes() for n in ("a.yaml", "b.yaml")}


def test_output_directory_is_redirected_across_profiles_and_counted(tmp_path: Path) -> None:
    root, _ = _project(tmp_path)
    old_dir, new_dir = "runs/r2-final/old/flux-http", "runs/r3-gpu/new/flux-http"
    targets = [("configs/a.yaml", 1), ("configs/b.yaml", 1)]
    report = rb.redirect_profiles(root, old_dir, new_dir, targets)
    assert len(report) == 2
    for name in ("a.yaml", "b.yaml"):
        text = (root / "configs" / name).read_text(encoding="utf-8")
        assert f"output_directory: ./{new_dir}\n" in text and old_dir not in text
    with pytest.raises(rb.RebindError, match="expected 5"):
        rb.redirect_profiles(root, new_dir, "runs/x/y", [("configs/a.yaml", 5)])


def test_an_existing_new_output_directory_is_refused(tmp_path: Path) -> None:
    root, _ = _project(tmp_path)
    (root / "runs" / "r3-gpu" / "new" / "flux-http").mkdir(parents=True)
    with pytest.raises(rb.RebindError, match="already exists"):
        rb.redirect_profiles(
            root,
            "runs/r2-final/old/flux-http",
            "runs/r3-gpu/new/flux-http",
            [("configs/a.yaml", 1)],
        )
    assert "runs/r2-final/old/flux-http" in (root / "configs" / "a.yaml").read_text(
        encoding="utf-8"
    )


def test_a_directory_count_mismatch_in_any_profile_writes_nothing(tmp_path: Path) -> None:
    root, _ = _project(tmp_path)
    before = (root / "configs" / "a.yaml").read_bytes()
    with pytest.raises(rb.RebindError, match=r"b\.yaml: found 1 output_directory"):
        rb.redirect_profiles(
            root,
            "runs/r2-final/old/flux-http",
            "runs/r3-gpu/new/flux-http",
            [("configs/a.yaml", 1), ("configs/b.yaml", 2)],
        )
    assert (root / "configs" / "a.yaml").read_bytes() == before


@pytest.mark.parametrize(
    "bad",
    ["configs/x.json", "runs/../configs/a.yaml", "runs\\new.json", "runs//x.json", "/runs/x.json"],
)
def test_new_report_paths_outside_the_evidence_tree_are_refused(tmp_path: Path, bad: str) -> None:
    root, _ = _project(tmp_path)
    with pytest.raises(rb.RebindError):
        rb.rebind_profiles(root, _OLD, bad, [("configs/a.yaml", 1)])


def test_missing_new_report_profile_or_targets_are_refused(tmp_path: Path) -> None:
    root, _ = _project(tmp_path)
    with pytest.raises(rb.RebindError, match="not a file"):
        rb.rebind_profiles(root, _OLD, "runs/none.json", [("configs/a.yaml", 1)])
    with pytest.raises(rb.RebindError, match="profile not found"):
        rb.rebind_profiles(root, _OLD, _NEW, [("configs/none.yaml", 1)])
    with pytest.raises(rb.RebindError, match="at least one"):
        rb.rebind_profiles(root, _OLD, _NEW, [])
    with pytest.raises(rb.RebindError, match="at least one"):
        rb.redirect_profiles(root, "runs/a", "runs/b", [])
    with pytest.raises(rb.RebindError, match="named twice"):
        rb.rebind_profiles(root, _OLD, _NEW, [("configs/a.yaml", 1), ("configs/a.yaml", 1)])


def test_a_profile_outside_the_root_is_refused(tmp_path: Path) -> None:
    (tmp_path / "root").mkdir()
    root, _ = _project(tmp_path / "root")
    (tmp_path / "outside.yaml").write_text(_profile_a(), encoding="utf-8")
    with pytest.raises(rb.RebindError, match="outside the project root"):
        rb.rebind_profiles(root, _OLD, _NEW, [("../outside.yaml", 1)])


def test_crlf_and_a_mismatched_digest_line_are_refused(tmp_path: Path) -> None:
    root, _ = _project(tmp_path)
    (root / "configs" / "a.yaml").write_bytes(_profile_a().replace("\n", "\r\n").encode())
    with pytest.raises(rb.RebindError, match="CRLF"):
        rb.rebind_profiles(root, _OLD, _NEW, [("configs/a.yaml", 1)])
    broken = _profile_a().replace("concurrency_evidence_sha256", "http_evidence_sha256")
    (root / "configs" / "a.yaml").write_bytes(broken.encode())
    with pytest.raises(rb.RebindError, match="no matching"):
        rb.rebind_profiles(root, _OLD, _NEW, [("configs/a.yaml", 1)])


def test_main_modes_return_zero_or_two_and_never_mix(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root, digest = _project(tmp_path)
    base = ["--project-root", str(root)]
    pair = [*base, "--old", _OLD, "--new", _NEW]
    both = ["--target", "configs/a.yaml=1", "--target", "configs/b.yaml=1"]
    directory = ["--output-dir", "runs/r2-final/old/flux-http", "runs/r3-gpu/new/flux-http"]
    assert rb.main([*directory, *base, *both]) == 0
    capsys.readouterr()
    assert rb.main([*pair, *both]) == 0
    assert capsys.readouterr().out.count(digest) == 2
    assert rb.main([*pair, "--target", "configs/a.yaml=1"]) == 2
    assert "refused:" in capsys.readouterr().err
    assert rb.main([*pair, "--target", "configs/a.yaml"]) == 2
    assert rb.main([*pair, *directory, *both]) == 2
    assert rb.main([*base, *both]) == 2


@settings(max_examples=40, deadline=None)
@given(
    quote=st.sampled_from(["", "'", '"']),
    digest=st.text(alphabet="0123456789abcdef", min_size=64, max_size=64),
    comment=st.sampled_from(["", "  # note"]),
    indent=st.integers(min_value=0, max_value=8),
)
def test_rebind_text_replaces_only_the_matching_pair(
    quote: str, digest: str, comment: str, indent: int
) -> None:
    pad = " " * indent
    text = (
        f"{pad}x_evidence_path: ./{_OLD}\n"
        f"{pad}x_evidence_sha256: {quote}{digest}{quote}{comment}\n"
        f"{pad}y_evidence_path: ./{_OTHER}\n"
        f"{pad}y_evidence_sha256: {_DIGEST_B}\n"
    )
    result, count = rb.rebind_text(text, _OLD, _NEW, _DIGEST_A)
    assert count == 1
    lines = result.split("\n")
    assert lines[0] == f"{pad}x_evidence_path: ./{_NEW}"
    assert lines[1].startswith(f"{pad}x_evidence_sha256: {quote}{_DIGEST_A}{quote}")
    assert lines[2:] == text.split("\n")[2:]
    assert rb.rebind_text(result, _OLD, _NEW, _DIGEST_A)[1] == 0
