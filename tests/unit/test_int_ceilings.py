"""R3-CEILING-SWEEP commit B (decision 315): integer settings keep a floor and no source ceiling.

The table-driven tests walk the pydantic field metadata of every integer field whose ceiling was a
deployment choice or an echo of one. The sink tests prove the three places where a removed ceiling
would otherwise become an overflow: a count bound into SQLite, a C ``int`` handed to a library,
and a size that becomes an allocation (``read(limit + 1)``).
"""

from __future__ import annotations

import ast
import importlib
import io
import sqlite3
import zipfile
from pathlib import Path
from typing import Annotated, Any

import annotated_types
import pytest
from fastapi.testclient import TestClient
from hypothesis import given
from hypothesis import strategies as st
from pydantic import TypeAdapter, ValidationError

from image_correction.concept_retrieval_contracts import MAX_WIRE_TEXT_CHARACTERS
from image_correction.knowledge_api import GatewayPrincipal, create_knowledge_app
from image_correction.safe_artifact_io import read_at_most
from image_correction.vlm_evidence import EVIDENCE_WRITE_FAILURE_POLICIES, VlmCompletionEvidenceSink
from image_correction.wait_limits import (
    DATETIME_OFFSET_MAX_SECONDS,
    INT32_MAX,
    SQLITE_COUNT_LIMIT_MAX,
    UINT32_MAX,
    WAIT_PLATFORM_MAX_SECONDS,
    bounded_int32,
    bounded_offset,
    milliseconds_to_seconds,
)
from tests.unit.ceiling_free_int_fields import CAPPED_INT_FIELDS, CEILING_FREE_INT_FIELDS
from tests.unit.test_knowledge_api import (
    FixedAuthorizer,
    _api_settings,
    _import_limits,
    _public_runtime,
    _store,
)

_IDS = [f"{cls}.{field}" for _, cls, field, _ in CEILING_FREE_INT_FIELDS]
_HUGE = (10**18, 2**63, 10**400)


def _field(module: str, cls: str, field: str) -> tuple[TypeAdapter[Any], list[Any]]:
    model = getattr(importlib.import_module(f"image_correction.{module}"), cls)
    info = model.model_fields[field]
    return TypeAdapter(Annotated[info.annotation, *info.metadata]), list(info.metadata)


def _floor(metadata: list[Any]) -> tuple[int, bool]:
    """The exclusive (``gt``) or inclusive (``ge``) lower bound; every field here has one."""

    for item in metadata:
        if isinstance(item, annotated_types.Gt):
            return int(item.gt), True  # type: ignore[call-overload]
        if isinstance(item, annotated_types.Ge):
            return int(item.ge), False  # type: ignore[call-overload]
    raise AssertionError("a ceiling-free integer field keeps a floor")


@pytest.mark.parametrize(("module", "cls", "field", "optional"), CEILING_FREE_INT_FIELDS, ids=_IDS)
def test_int_field_has_a_floor_and_no_ceiling(
    module: str, cls: str, field: str, optional: bool
) -> None:
    adapter, metadata = _field(module, cls, field)
    assert not [m for m in metadata if isinstance(m, (annotated_types.Le, annotated_types.Lt))]
    floor, exclusive = _floor(metadata)
    # A value far above every former ceiling, a 64-bit overflow and a non-float-sized int pass.
    for value in _HUGE:
        assert adapter.validate_python(value) == value
    # Below the floor and (when exclusive) the floor itself are refused.
    with pytest.raises(ValidationError):
        adapter.validate_python(floor - 1)
    if exclusive:
        with pytest.raises(ValidationError):
            adapter.validate_python(floor)
    else:
        assert adapter.validate_python(floor) == floor
    if optional:
        assert adapter.validate_python(None) is None
    else:
        with pytest.raises(ValidationError):
            adapter.validate_python(None)


@pytest.mark.parametrize(("module", "cls", "field", "optional"), CEILING_FREE_INT_FIELDS, ids=_IDS)
@given(value=st.integers(min_value=-(10**6), max_value=10**6))
def test_int_field_accepts_exactly_the_values_above_its_floor(
    module: str, cls: str, field: str, optional: bool, value: int
) -> None:
    adapter, metadata = _field(module, cls, field)
    floor, exclusive = _floor(metadata)
    multiple = next(
        (m.multiple_of for m in metadata if isinstance(m, annotated_types.MultipleOf)), 1
    )
    if (value > floor or (not exclusive and value == floor)) and value % multiple == 0:
        assert adapter.validate_python(value) == value
    else:
        with pytest.raises(ValidationError):
            adapter.validate_python(value)


_CAPPED_IDS = [f"{cls}.{field}" for _, cls, field, _ in CAPPED_INT_FIELDS]
_WIDTHS = {
    "CONCEPT_WIRE_TEXT": MAX_WIRE_TEXT_CHARACTERS,
    "INT32_MAX": INT32_MAX,
    "UINT32_MAX": UINT32_MAX,
    "SQLITE_COUNT_LIMIT_MAX": SQLITE_COUNT_LIMIT_MAX,
}


@pytest.mark.parametrize(("module", "cls", "field", "width"), CAPPED_INT_FIELDS, ids=_CAPPED_IDS)
def test_width_bounded_int_field_accepts_its_width_and_refuses_one_more(
    module: str, cls: str, field: str, width: str
) -> None:
    adapter, metadata = _field(module, cls, field)
    bound = _WIDTHS[width]
    uppers = [m for m in metadata if isinstance(m, (annotated_types.Le, annotated_types.Lt))]
    assert [getattr(m, "le", None) for m in uppers] == [bound]
    assert adapter.validate_python(bound) == bound
    with pytest.raises(ValidationError):
        adapter.validate_python(bound + 1)
    floor, _ = _floor(metadata)
    with pytest.raises(ValidationError):
        adapter.validate_python(floor - 1)


def test_knowledge_records_page_limit_follows_the_configured_scan_limit(
    project_root: Path, project_tmp: Path
) -> None:
    # Decision 315 keeps the native SQLite bound above and configures the HTTP page boundary.
    public_runtime = _public_runtime()
    settings = _api_settings(record_scan_limit=17, public_page_size=public_runtime.page_size)
    app = create_knowledge_app(
        store=_store(project_root, project_tmp),
        import_limits=_import_limits(),
        api_settings=settings,
        public_runtime=public_runtime,
        record_scan_limit=settings.record_scan_limit,
        authorizer=FixedAuthorizer(GatewayPrincipal("curator-7")),
    )
    with TestClient(app) as client:
        accepted = client.get("/knowledge-v1/records", params={"limit": settings.record_scan_limit})
        refused = client.get(
            "/knowledge-v1/records", params={"limit": settings.record_scan_limit + 1}
        )
    assert accepted.status_code == 200, accepted.text
    assert refused.status_code == 422, refused.text


# --- the integer width bounds -------------------------------------------------------------


def test_sqlite_count_limit_leaves_headroom_below_a_signed_64_bit_bind() -> None:
    assert SQLITE_COUNT_LIMIT_MAX + 1 < 2**63 - 1
    connection = sqlite3.connect(":memory:")
    try:
        connection.execute("create table t(a)")
        connection.execute("insert into t values (1)")
        for limit in (SQLITE_COUNT_LIMIT_MAX, SQLITE_COUNT_LIMIT_MAX + 1):
            assert connection.execute("select a from t limit ?", (limit,)).fetchall() == [(1,)]
        # The failure the cap prevents: an int above the signed 64-bit range cannot be bound.
        with pytest.raises(OverflowError):
            connection.execute("select a from t limit ?", (2**63,))
    finally:
        connection.close()


def test_c_int_helpers_cap_before_the_conversion_that_would_overflow() -> None:
    assert bounded_int32(5) == 5
    assert bounded_int32(10**400) == INT32_MAX
    assert milliseconds_to_seconds(1_500) == 1.5
    assert milliseconds_to_seconds(10**400) == INT32_MAX / 1_000
    with pytest.raises(OverflowError):
        _ = 10**400 / 1_000


def test_the_datetime_offset_cap_holds_in_both_directions() -> None:
    from datetime import UTC, datetime, timedelta

    assert float(1_000 * 366 * 86_400) == DATETIME_OFFSET_MAX_SECONDS
    assert bounded_offset(10**400) == DATETIME_OFFSET_MAX_SECONDS
    now = datetime.now(UTC)
    offset = timedelta(seconds=bounded_offset(10**400))
    assert now + offset > now
    assert now - offset < now
    # Clock readings from the year 1003 to 8997 stay inside datetime's 1..9999 range.
    assert datetime(8997, 1, 1, tzinfo=UTC) + offset < datetime.max.replace(tzinfo=UTC)
    assert datetime(1003, 12, 31, tzinfo=UTC) - offset > datetime.min.replace(tzinfo=UTC)


# --- bounded reads ------------------------------------------------------------------------


def test_a_huge_read_size_is_not_an_allocation() -> None:
    payload = b"x" * 100
    with io.BufferedReader(io.BytesIO(payload)) as buffered, pytest.raises(OverflowError):
        buffered.read(2**63)
    for size in (101, 10**12, 2**63, 2**64, 10**400):
        assert read_at_most(io.BytesIO(payload), size) == payload
        assert read_at_most(io.BufferedReader(io.BytesIO(payload)), size) == payload


@given(
    payload=st.binary(max_size=4_096),
    size=st.integers(min_value=0, max_value=10**6),
)
def test_read_at_most_is_a_prefix_of_exactly_the_requested_length(
    payload: bytes, size: int
) -> None:
    assert read_at_most(io.BytesIO(payload), size) == payload[:size]


def test_read_at_most_reads_in_bounded_chunks() -> None:
    sizes: list[int] = []

    class Recording(io.BytesIO):
        def read(self, size: int | None = -1) -> bytes:
            assert size is not None
            sizes.append(size)
            return super().read(size)

    data = b"y" * (3 * 1_048_576 + 5)
    assert read_at_most(Recording(data), 10**18) == data
    assert max(sizes) == 1_048_576


def test_a_zip_member_read_does_not_preallocate_the_requested_size(tmp_path: Path) -> None:
    # ``knowledge_import`` reads ``archive.open(member).read(bounded_ssize(limit + 1))``:
    # ZipExtFile reads in chunks bounded by the member's compressed size, so it needs no
    # ``read_at_most``, but ``read`` itself refuses a size above ``sys.maxsize`` (round 2).
    archive_path = tmp_path / "bundle.zip"
    with zipfile.ZipFile(archive_path, "w") as archive:
        archive.writestr("a", b"z" * 100)
    with zipfile.ZipFile(archive_path) as archive, archive.open("a") as member:
        assert member.read(2**62 + 1) == b"z" * 100


_SRC = Path(importlib.import_module("image_correction").__file__ or "").resolve().parent
_READ_EXEMPT = {
    "vast_host.py": "rental-host module with its own validators (ledger-exempt, Sweep-2 candidate)",
}


def _unbounded_limit_reads(tree: ast.AST) -> list[int]:
    """Lines of ``<stream>.read(<limit> + 1)``: the size comes from a profile limit."""

    lines: list[int] = []
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "read"
            and len(node.args) == 1
            and isinstance(node.args[0], ast.BinOp)
            and isinstance(node.args[0].op, ast.Add)
            and isinstance(node.args[0].right, ast.Constant)
            and node.args[0].right.value == 1
            and not _source_constant(node.args[0].left)
        ):
            lines.append(node.lineno)
    return lines


def _source_constant(node: ast.AST) -> bool:
    """A literal, a module constant (``MAX_X``), ``len(...)`` of data in hand, or a shift of them.

    These are fixed by the source or by bytes already read, never by a profile value.
    """

    if isinstance(node, ast.Constant):
        return True
    if isinstance(node, ast.Name):
        return node.id.lstrip("_").isupper()
    if isinstance(node, ast.Call):
        return isinstance(node.func, ast.Name) and node.func.id == "len"
    if isinstance(node, ast.BinOp):
        return _source_constant(node.left) and _source_constant(node.right)
    return False


def test_no_reader_preallocates_a_profile_limit() -> None:
    offenders = []
    for path in sorted(_SRC.glob("*.py")):
        if path.name in _READ_EXEMPT:
            continue
        offenders += [
            f"{path.name}:{line}"
            for line in _unbounded_limit_reads(ast.parse(path.read_text(encoding="utf-8")))
        ]
    assert not offenders, f"use safe_artifact_io.read_at_most for a limit-sized read: {offenders}"


def test_the_read_ledger_detects_an_unbounded_read() -> None:
    bad = ast.parse("def f(handle, limit):\n    return handle.read(limit + 1)\n")
    good = ast.parse("def f(handle, limit):\n    return read_at_most(handle, limit + 1)\n")
    constant = ast.parse("def f(handle):\n    return handle.read(4_096 + 1)\n")
    assert _unbounded_limit_reads(bad) == [2]
    assert _unbounded_limit_reads(good) == []
    assert _unbounded_limit_reads(constant) == []
    for source in ("MAX_BYTES + 1", "(1 << 20) + 1", "len(expected) + 1", "_LIMIT + 1"):
        fixed = ast.parse(f"def f(handle, expected):\n    return handle.read({source})\n")
        assert _unbounded_limit_reads(fixed) == []
    attribute = ast.parse("def f(handle, cfg):\n    return handle.read(cfg.max_bytes + 1)\n")
    assert _unbounded_limit_reads(attribute) == [2]


def test_the_exempt_modules_exist() -> None:
    assert all((_SRC / name).is_file() for name in _READ_EXEMPT)


# --- int use sites ------------------------------------------------------------------------

_LISTENER_KEYWORDS = {
    "backlog": "bounded_int32",
    "limit_concurrency": "bounded_int32",
    "timeout_keep_alive": "bounded_wait",
    "timeout_graceful_shutdown": "bounded_wait",
}


def _calls(node: ast.AST) -> set[str]:
    return {
        sub.func.id
        for sub in ast.walk(node)
        if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Name)
    }


def _unwrapped_int_sinks(tree: ast.AST) -> list[int]:
    """Lines of a listener keyword or ``PRAGMA busy_timeout`` value that skips its width cap."""

    lines: list[int] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            for keyword in node.keywords:
                helper = _LISTENER_KEYWORDS.get(keyword.arg or "")
                if helper is not None and helper not in _calls(keyword.value):
                    lines.append(keyword.value.lineno)
        elif isinstance(node, ast.JoinedStr):
            text = "".join(
                part.value for part in node.values if isinstance(part, ast.Constant)
            ).lower()
            if "pragma busy_timeout" in text and "bounded_int32" not in _calls(node):
                lines.append(node.lineno)
    return lines


def test_every_listener_and_sqlite_int_sink_goes_through_its_width_cap() -> None:
    offenders = []
    seen = 0
    for path in sorted(_SRC.glob("*.py")):
        if path.name.startswith("vast_"):
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        offenders += [f"{path.name}:{line}" for line in _unwrapped_int_sinks(tree)]
        seen += sum(
            1
            for node in ast.walk(tree)
            if isinstance(node, ast.keyword) and node.arg in _LISTENER_KEYWORDS
        )
    assert seen >= 21, "the ledger found fewer listener sinks than the seven uvicorn call sites"
    assert not offenders, f"cap these values with wait_limits before the C call: {offenders}"


def test_the_int_sink_ledger_detects_an_uncapped_value() -> None:
    bad = ast.parse("server(backlog=settings.backlog, timeout_keep_alive=int(settings.keep))\n")
    pragma = ast.parse('connection.execute(f"PRAGMA busy_timeout = {timeout_ms}")\n')
    good = ast.parse(
        "server(backlog=bounded_int32(a), timeout_keep_alive=int(bounded_wait(b)))\n"
        'connection.execute(f"PRAGMA busy_timeout = {bounded_int32(t)}")\n'
    )
    assert len(_unwrapped_int_sinks(bad)) == 2
    assert len(_unwrapped_int_sinks(pragma)) == 1
    assert _unwrapped_int_sinks(good) == []


def test_evidence_pruning_survives_a_retention_beyond_the_float_range(tmp_path: Path) -> None:
    root = tmp_path / "evidence"
    root.mkdir()
    sink = VlmCompletionEvidenceSink(
        root,
        persist_reasoning_text=False,
        on_write_failure=EVIDENCE_WRITE_FAILURE_POLICIES[0],
        retention_seconds=10**400,
        max_records=10**400,
    )
    # ``clock() - 10**400`` raised OverflowError before the retention went through the cap.
    assert sink.prune() == 0


@pytest.mark.asyncio
async def test_a_stage_deadline_beyond_the_float_range_is_capped_not_an_overflow(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio

    from image_correction.generation_pipeline import GenerationPipelineService

    timeout = asyncio.timeout
    observed: list[float | None] = []

    def observe(delay: float | None) -> asyncio.Timeout:
        observed.append(delay)
        return timeout(delay)

    async def work() -> str:
        return "done"

    monkeypatch.setattr(asyncio, "timeout", observe)
    assert await GenerationPipelineService._within_stage("planning", 10**400, work) == "done"
    assert observed == [WAIT_PLATFORM_MAX_SECONDS]
