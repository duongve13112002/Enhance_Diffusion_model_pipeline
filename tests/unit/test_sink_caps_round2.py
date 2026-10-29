"""R3-CEILING-SWEEP fix round 2 (decisions 130, 315): a now-unbounded number meets a narrower sink.

A removed profile ceiling is only safe where the last hop to a Python or C function caps the value
by the mechanism of that function: ``sys.maxsize`` for ``islice`` and ``read``, the C ``int`` for
``torch.set_num_threads``. The behavioural tests run the real validation code with a limit of
``2**63`` and ``10**400``; the AST ledgers keep a future call site from skipping the cap.
"""

from __future__ import annotations

import ast
import importlib
import shutil
import sys
import zipfile
from pathlib import Path
from types import SimpleNamespace
from typing import Annotated, Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import TypeAdapter, ValidationError

from image_correction.claude_settings import _usd_amount
from image_correction.config import ConfigurationError, load_runtime_settings
from image_correction.knowledge_infor_import import _scan_folder, scan_infor_folders
from image_correction.managed_embeddings import ManagedEmbeddingError, ManagedEmbeddingService
from image_correction.openai_embeddings import _validate_embedding_inputs
from image_correction.wait_limits import bounded_ssize

_HUGE = (2**63 - 1, 2**63, 10**400)
_SRC = Path(importlib.import_module("image_correction").__file__ or "").resolve().parent
_REPO = _SRC.parents[1]


@given(st.integers(min_value=0, max_value=10**400))
def test_bounded_ssize_is_the_identity_below_the_cap_and_the_cap_above(value: int) -> None:
    assert bounded_ssize(value) == min(value, sys.maxsize)
    assert 0 <= bounded_ssize(value) <= sys.maxsize


@pytest.mark.parametrize("limit", _HUGE)
def test_managed_text_batch_bound_beyond_sys_maxsize_still_admits_a_valid_batch(limit: int) -> None:
    settings = SimpleNamespace(
        max_batch_inputs=limit, max_input_characters=100, max_total_characters=1_000
    )
    service = SimpleNamespace(_settings=settings)
    validate = ManagedEmbeddingService._validate_inputs
    checked = validate(service, ["one", "two"])  # type: ignore[arg-type]
    assert checked == ("one", "two")


@pytest.mark.parametrize("limit", _HUGE)
def test_managed_image_batch_bound_beyond_sys_maxsize_is_read_not_refused_as_unreadable(
    limit: int,
) -> None:
    service = SimpleNamespace(_settings=SimpleNamespace(max_batch_inputs=limit))
    with pytest.raises(ManagedEmbeddingError) as raised:
        ManagedEmbeddingService._validate_images(service, [])  # type: ignore[arg-type]
    # An empty batch is outside the bound; "could not be read safely" would be the islice error.
    assert "outside its configured bound" in str(raised.value)


@pytest.mark.parametrize("limit", _HUGE)
def test_openai_embedding_batch_bound_beyond_sys_maxsize_still_admits_a_valid_batch(
    limit: int,
) -> None:
    config = SimpleNamespace(max_batch_size=limit, max_input_characters=100)
    assert _validate_embedding_inputs(config, ["one"]) == ("one",)  # type: ignore[arg-type]


@pytest.mark.parametrize("limit", _HUGE)
def test_infor_folder_scans_with_a_count_bound_beyond_sys_maxsize_list_the_directory(
    tmp_path: Path, limit: int
) -> None:
    rule = SimpleNamespace(
        max_folders=limit,
        max_images_per_folder=limit,
        infor_filename="infor.txt",
        variants_filename=None,
    )
    folders, issues = scan_infor_folders(tmp_path, rule, None)  # type: ignore[arg-type]
    assert folders == []
    assert [issue.code for issue in issues] == ["no_folders"]
    keyword = tmp_path / "keyword"
    keyword.mkdir()
    issues_before: list[Any] = []
    # Reaching the end of ``_scan_folder`` (an infor.txt-less folder is an issue, not a crash)
    # proves the listing itself was not refused.
    _scan_folder(keyword, rule, None, issues_before)  # type: ignore[arg-type]
    assert all(issue.code != "folder_unreadable" for issue in issues_before)


@pytest.mark.parametrize("limit", _HUGE)
def test_a_zip_member_read_with_a_size_limit_beyond_sys_maxsize_returns_the_member(
    tmp_path: Path, limit: int
) -> None:
    archive_path = tmp_path / "bundle.zip"
    with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("a", b"z" * 100)
    with zipfile.ZipFile(archive_path) as archive, archive.open("a") as member:
        assert member.read(bounded_ssize(limit + 1)) == b"z" * 100


# --- ledgers -----------------------------------------------------------------------------


def _call_name(node: ast.Call) -> str:
    if isinstance(node.func, ast.Name):
        return node.func.id
    if isinstance(node.func, ast.Attribute):
        return node.func.attr
    return ""


def _uncapped_islice_stops(tree: ast.AST) -> list[int]:
    """Lines of ``islice(it, <stop>)`` whose stop is not wrapped in ``bounded_ssize``."""

    lines: list[int] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and _call_name(node) == "islice" and len(node.args) >= 2:
            stop = node.args[1]
            if isinstance(stop, ast.Constant):
                continue
            if not (isinstance(stop, ast.Call) and _call_name(stop) == "bounded_ssize"):
                lines.append(node.lineno)
    return lines


_THREAD_SINKS = {"set_num_threads", "set_num_interop_threads"}


def _uncapped_thread_counts(tree: ast.AST) -> list[int]:
    """Lines of a torch thread-count call whose argument skips the C ``int`` cap."""

    lines: list[int] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and _call_name(node) in _THREAD_SINKS and node.args:
            argument = node.args[0]
            if isinstance(argument, ast.Constant):
                continue
            if isinstance(argument, ast.Call) and _call_name(argument) in {"bounded_int32", "min"}:
                continue
            lines.append(node.lineno)
    return lines


def _scan(check: Any) -> list[str]:
    offenders: list[str] = []
    for path in sorted(_SRC.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        offenders += [f"{path.name}:{line}" for line in check(tree)]
    return offenders


def test_every_islice_stop_goes_through_bounded_ssize() -> None:
    offenders = _scan(_uncapped_islice_stops)
    assert not offenders, f"cap the stop with wait_limits.bounded_ssize: {offenders}"


def test_every_torch_thread_count_goes_through_the_c_int_cap() -> None:
    offenders = _scan(_uncapped_thread_counts)
    assert not offenders, f"cap the thread count with wait_limits.bounded_int32: {offenders}"


def test_the_ledgers_detect_an_uncapped_value() -> None:
    bad = ast.parse("tuple(islice(items, limit + 1))\nsorted(islice(a, n))\n")
    good = ast.parse("tuple(islice(items, bounded_ssize(limit + 1)))\nislice(a, 3)\n")
    assert len(_uncapped_islice_stops(bad)) == 2
    assert _uncapped_islice_stops(good) == []
    bad_threads = ast.parse(
        "torch.set_num_threads(cfg.threads)\ntorch.set_num_interop_threads(n)\n"
    )
    good_threads = ast.parse(
        "torch.set_num_threads(bounded_int32(cfg.threads))\n"
        "torch.set_num_threads(min(a, 2**31 - 1))\n"
    )
    assert len(_uncapped_thread_counts(bad_threads)) == 2
    assert _uncapped_thread_counts(good_threads) == []


def test_the_thread_ledger_covers_the_known_sink_files() -> None:
    covered = {
        path.name
        for path in _SRC.glob("*.py")
        if any(
            isinstance(node, ast.Call) and _call_name(node) in _THREAD_SINKS
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        )
    }
    assert {
        "dino_backend.py",
        "editor_worker.py",
        "embedding_gemma2_backend.py",
        "ocr_worker_core.py",
        "qwen_embedding_backend.py",
    } <= covered


# --- float fields ------------------------------------------------------------------------


def test_a_usd_amount_beyond_the_float_range_is_a_value_error_not_an_overflow() -> None:
    for value in (10**400, -(10**400)):
        with pytest.raises(ValueError, match="finite and not negative"):
            _usd_amount(value)
    assert _usd_amount(3) == 3.0


def _profile_copy(tmp_path: Path, mutate: Any) -> Path:
    import yaml

    root = tmp_path / "root"
    (root / "configs").mkdir(parents=True)
    data = yaml.safe_load((_REPO / "configs" / "dev.yaml").read_text(encoding="utf-8"))
    mutate(data)
    (root / "configs" / "profile.yaml").write_text(yaml.safe_dump(data), encoding="utf-8")
    return root


def test_a_huge_int_in_a_price_field_is_a_configuration_error(tmp_path: Path) -> None:
    def baseline(data: dict[str, Any]) -> None:
        return None

    def huge(data: dict[str, Any]) -> None:
        prices = data["claude"]["escalation"]["budget"]["usd"]["prices_usd_per_mtok"]
        prices["claude-haiku-5-5"]["standard"]["input"] = 10**400

    good = _profile_copy(tmp_path / "good", baseline)
    assert load_runtime_settings(Path("configs") / "profile.yaml", good)
    bad = _profile_copy(tmp_path / "bad", huge)
    with pytest.raises(ConfigurationError):
        load_runtime_settings(Path("configs") / "profile.yaml", bad)
    shutil.rmtree(tmp_path / "good")
    shutil.rmtree(tmp_path / "bad")


def test_the_loader_maps_an_overflow_inside_validation_to_a_configuration_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _profile_copy(tmp_path, lambda data: None)

    def overflow(*_args: object, **_kwargs: object) -> None:
        raise OverflowError("int too large to convert to float")

    config_module = importlib.import_module("image_correction.config")
    monkeypatch.setattr(config_module.RuntimeSettings, "model_validate", overflow)
    with pytest.raises(ConfigurationError):
        load_runtime_settings(Path("configs") / "profile.yaml", root)
    shutil.rmtree(root)


def _dino_field(name: str) -> TypeAdapter[Any]:
    model = importlib.import_module("image_correction.config").DinoSettings
    info = model.model_fields[name]
    if not info.metadata:
        return TypeAdapter(info.annotation)
    return TypeAdapter(Annotated[(info.annotation, *info.metadata)])


@pytest.mark.parametrize("field", ["rgb_mean", "rgb_std"])
@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
def test_dino_normalisation_floats_refuse_nan_and_infinity(field: str, bad: float) -> None:
    adapter = _dino_field(field)
    assert adapter.validate_python((0.5, 0.5, 0.5)) == (0.5, 0.5, 0.5)
    for position in range(3):
        values = [0.5, 0.5, 0.5]
        values[position] = bad
        with pytest.raises(ValidationError):
            adapter.validate_python(tuple(values))
