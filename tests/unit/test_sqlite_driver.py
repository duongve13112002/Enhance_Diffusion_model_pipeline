"""CPU live driver selection, DB-API compatibility and bounded mixed-WAL probes."""

from __future__ import annotations

import ast
import importlib
import multiprocessing
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

import image_correction
from image_correction.config import SqliteSettings, load_runtime_settings
from image_correction.gemini_call_ledger import GeminiCallLedger, GeminiCallLedgerError
from image_correction.knowledge_store import KnowledgeStore, KnowledgeStoreError, _rollback
from image_correction.reference_retrieval import (
    HybridReferenceRetriever,
    HybridRetrievalError,
    build_retrieval_snapshot,
)
from image_correction.sqlite_driver import (
    SqliteDriver,
    SqlitePolicy,
    SqliteSetupError,
    sqlite_version_tuple,
    wal_reset_fixed,
)
from tests.unit.test_knowledge_store import store_limits
from tests.unit.test_reference_retrieval import record, retrieval_settings

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "src" / "image_correction"


def policy(name):
    return SqlitePolicy(
        name, "3.51.3", "CPU legacy-driver compatibility probe" if name == "stdlib" else None
    )


@pytest.fixture(params=["stdlib", "pysqlite3"])
def driver(request):
    return SqliteDriver(policy(request.param))


def test_source_origin():
    assert Path(image_correction.__file__).resolve().parent == SOURCE.resolve()


def sqlite_imports(source):
    """Resolve importlib aliases and literal module names without executing source."""
    tree = ast.parse(source)
    aliases = {"__import__": "__import__"}
    values = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                aliases[alias.asname or alias.name.split(".")[0]] = (
                    alias.name if alias.asname else alias.name.split(".")[0]
                )
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                aliases[alias.asname or alias.name] = f"{node.module}.{alias.name}"
        elif isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant):
            for target in node.targets:
                if isinstance(target, ast.Name) and isinstance(node.value.value, str):
                    values[target.id] = node.value.value

    def qualified(node):
        if isinstance(node, ast.Name):
            return aliases.get(node.id, node.id)
        if isinstance(node, ast.Attribute):
            return f"{qualified(node.value)}.{node.attr}"
        return ""

    found = []
    for node in ast.walk(tree):
        names = []
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            names = [node.module or ""]
        elif isinstance(node, ast.Call) and (
            qualified(node.func)
            in (
                "importlib.import_module",
                "importlib.util.find_spec",
                "__import__",
                "builtins.__import__",
            )
            or (
                isinstance(node.func, ast.Attribute)
                and node.func.attr in ("import_module", "__import__", "find_spec")
            )
        ):
            argument = (
                node.args[0]
                if node.args
                else next(
                    (item.value for item in node.keywords if item.arg in ("name", "fullname")),
                    None,
                )
            )
            if isinstance(argument, ast.Constant) and isinstance(argument.value, str):
                names = [argument.value]
            elif isinstance(argument, ast.Name):
                names = [values.get(argument.id, "")]
        if any(name.split(".")[0] in ("sqlite3", "pysqlite3") for name in names):
            found.append(node.lineno)
    return found


@pytest.mark.parametrize(
    "source",
    [
        'from importlib import import_module; import_module("sqlite3")',
        'from importlib import import_module as load; load("sqlite3")',
        'import importlib as loader; loader.import_module("sqlite3")',
        'import importlib.util; importlib.util.find_spec("sqlite3")',
        'import importlib.util as util; util.find_spec("sqlite3")',
        'from importlib.util import find_spec as find; find(fullname="sqlite3")',
        'import builtins as b; b.__import__("sqlite3")',
        'from builtins import __import__ as load; load("sqlite3")',
        'from importlib import import_module as load; name = "pysqlite3"; load(name)',
        "import sqlite3 as sql",
        'import importlib; loader = importlib; loader.import_module("sqlite3")',
        'self.importer.import_module("sqlite3")',
        'import importlib; importlib.__import__("sqlite3")',
        'self.importer.find_spec("pysqlite3")',
    ],
)
def test_import_linter_aliases(source):
    assert sqlite_imports(source)


def test_driver_import_chokepoint():
    exceptions = {
        "src/image_correction/sqlite_driver.py",
        "src/image_correction/correction_jobs.py",
    }  # Temporary part-2 exception.
    found = set()
    for directory in (ROOT / "src", ROOT / "scripts"):
        for path in directory.rglob("*.py"):
            lines = sqlite_imports(path.read_text(encoding="utf-8"))
            if lines:
                module_path = path.relative_to(ROOT).as_posix()
                found.add(module_path)
                assert module_path in exceptions, (module_path, lines)
    assert "src/image_correction/correction_jobs.py" in found
    tree = ast.parse((SOURCE / "sqlite_driver.py").read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Import):
            assert all(alias.name.split(".")[0] in sys.stdlib_module_names for alias in node.names)
        if isinstance(node, ast.ImportFrom):
            assert node.module.split(".")[0] in sys.stdlib_module_names


def test_selected_driver_unavailable_no_fallback(monkeypatch, project_tmp):
    original = importlib.import_module
    seen = []

    def blocked(name):
        seen.append(name)
        if name == "pysqlite3.dbapi2":
            raise ImportError("deliberately unavailable")
        return original(name)

    monkeypatch.setattr(importlib, "import_module", blocked)
    with pytest.raises(SqliteSetupError, match=r"pysqlite3.*unavailable"):
        GeminiCallLedger(
            project_tmp,
            ".tmp/no.sqlite3",
            sqlite_policy=policy("pysqlite3"),
            image_edit_limit=5,
            planner_limit=6,
            busy_timeout_ms=5_000,
        )
    assert seen == ["pysqlite3.dbapi2"]
    assert not (project_tmp / ".tmp/no.sqlite3").exists()


def test_import_order_no_alias_and_distinct_exceptions():
    stdlib = importlib.import_module("sqlite3")
    selected = SqliteDriver(policy("pysqlite3"))
    assert sys.modules["sqlite3"] is stdlib
    assert selected.Error is not stdlib.Error
    assert selected.OperationalError is not stdlib.OperationalError
    assert selected.IntegrityError is not stdlib.IntegrityError
    with closing(stdlib.connect(":memory:")) as connection:
        assert connection.execute("select sqlite_version()").fetchone()[0] == stdlib.sqlite_version
    assert selected.identity.sqlite_version == selected.module.sqlite_version


@pytest.mark.parametrize(
    "version,fixed",
    [
        ("3.9.0", False),
        ("3.49.1", False),
        ("3.51.2", False),
        ("3.51.3", True),
        ("3.53.4", True),
        ("3.50.6", False),
        ("3.50.7", True),
        ("3.44.5", False),
        ("3.44.6", True),
        ("3.45.0", False),
    ],
)
def test_fixed_version_boundaries(version, fixed):
    assert wal_reset_fixed(sqlite_version_tuple(version)) is fixed


@given(st.tuples(st.integers(0, 99), st.integers(0, 99), st.integers(0, 99)))
def test_numeric_triplet_invariant(parts):
    text = ".".join(str(part) for part in parts)
    assert sqlite_version_tuple(text) == parts
    assert wal_reset_fixed(parts) == (
        parts >= (3, 51, 3)
        or (parts[:2] == (3, 50) and parts[2] >= 7)
        or (parts[:2] == (3, 44) and parts[2] >= 6)
    )


@pytest.mark.parametrize(
    "field,value",
    [
        ("sqlite_driver", "SQLite3"),
        ("sqlite_driver", None),
        ("sqlite_driver", "pysqlite3 "),
        ("sqlite_minimum_version", "3.9"),
        ("sqlite_minimum_version", "3.51.3evil"),
        ("sqlite_minimum_version", "3.\u0665.3"),
        ("sqlite_accepted_risk", ""),
        ("sqlite_accepted_risk", "   "),
        ("sqlite_accepted_risk", True),
    ],
)
def test_configuration_rejects_ambiguous_policy(field, value):
    values = {
        "sqlite_driver": "pysqlite3",
        "sqlite_minimum_version": "3.51.3",
        "sqlite_accepted_risk": None,
    }
    values[field] = value
    with pytest.raises((ValidationError, ValueError)):
        SqliteSettings.model_validate(values)


@pytest.mark.parametrize(
    "field", ["sqlite_driver", "sqlite_minimum_version", "sqlite_accepted_risk"]
)
def test_configuration_requires_each_value(field):
    values = {
        "sqlite_driver": "pysqlite3",
        "sqlite_minimum_version": "3.51.3",
        "sqlite_accepted_risk": None,
    }
    del values[field]
    with pytest.raises(ValidationError):
        SqliteSettings.model_validate(values)


def test_profile_policy_and_override(project_tmp):
    resolved = load_runtime_settings("configs/dev.yaml", ROOT)
    owners = [
        resolved.settings.correction.store,
        resolved.settings.knowledge.store,
        resolved.settings.requirement_planner,
        resolved.settings.vlm_diagnostic,
    ]
    for owner in owners:
        assert owner.sqlite_policy == policy("pysqlite3")
    overridden = SqliteSettings(
        sqlite_driver="stdlib",
        sqlite_minimum_version="3.49.0",
        sqlite_accepted_risk="explicit CPU-only risk acceptance",
    )
    selected = SqliteDriver(overridden.sqlite_policy)
    assert selected.identity.driver == "stdlib"
    assert selected.identity.minimum_version == "3.49.0"
    assert selected.identity.accepted_risk == overridden.sqlite_accepted_risk
    tracked = subprocess.run(
        ["git", "ls-files", "--", "configs"],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.splitlines()
    # Overlays are partial by design (key fragments applied to a profile, never loaded alone), so
    # their blocks carry no store settings; every other tracked YAML is still checked.
    overlays = ROOT / "configs" / "overlays"
    inventory = [ROOT / name for name in tracked if name.endswith(".yaml")]
    assert inventory and any(overlays in path.parents for path in inventory)
    for profile in (path for path in inventory if overlays not in path.parents):
        data = yaml.safe_load(profile.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            continue
        for section in ("knowledge", "correction", "requirement_planner", "vlm_diagnostic"):
            block = data.get(section)
            if isinstance(block, dict):
                owner = block["store"] if section in ("knowledge", "correction") else block
                assert owner["sqlite_driver"] == "pysqlite3", profile
                assert owner["sqlite_minimum_version"] == "3.51.3", profile
                assert owner["sqlite_accepted_risk"] is None, profile


def test_minimum_gate_precedes_store_file_creation(project_tmp):
    with pytest.raises(SqliteSetupError, match="minimum"):
        KnowledgeStore(
            project_tmp,
            "denied/db.sqlite3",
            "denied/blobs",
            store_limits().model_copy(
                update={"sqlite_policy": SqlitePolicy("pysqlite3", "999.0.0", None)}
            ),
        )
    assert not (project_tmp / "denied").exists()


def test_live_identity_gate_and_cleanup(driver, monkeypatch):
    with closing(driver.connect(":memory:", isolation_level=None)) as connection:
        row = connection.execute("select sqlite_version(), sqlite_source_id()").fetchone()
        assert row == (driver.identity.sqlite_version, driver.identity.sqlite_source_id)
        # Static metadata must never replace the actual SQL measurement.
        monkeypatch.setattr(driver.module, "sqlite_version", "0.0.0")
        assert driver.connection_identity(connection) == driver.identity


@pytest.mark.parametrize("owner", ["knowledge", "ledger", "retrieval", "smoke"])
def test_wired_owner_dbapi_failures(driver, owner, project_tmp):
    selected = driver
    if owner == "knowledge":
        store = KnowledgeStore(
            project_tmp,
            "db.sqlite3",
            "blobs",
            store_limits().model_copy(update={"sqlite_policy": driver.policy}),
        )
        selected = store._sqlite
        connection = store._connect()
        assert store.sqlite_identity == driver.identity
    elif owner == "ledger":
        store = GeminiCallLedger(
            project_tmp,
            ".tmp/ledger.sqlite3",
            sqlite_policy=driver.policy,
            # One deadline covers the whole first bootstrap (open, WAL, DDL), so a budget near
            # the 25 ms this used to carry refused a slow Windows runner (R3-CI-FIX15); this
            # test never exercises contention.
            busy_timeout_ms=5_000,
            image_edit_limit=5,
            planner_limit=6,
        )
        selected = store._sqlite
        connection = store._connect()
        assert store.sqlite_identity == driver.identity
    elif owner == "retrieval":
        settings = retrieval_settings(project_tmp).model_copy(
            update={"sqlite_policy": driver.policy}
        )
        store = HybridReferenceRetriever(settings)
        selected = store._sqlite
        connection = selected.connect(":memory:", isolation_level=None)
        assert store.sqlite_identity == driver.identity
    else:
        # Smoke SQL helpers use a local selected adapter; exercised directly below too.
        connection = selected.connect(":memory:", isolation_level=None)
    with closing(connection):
        assert isinstance(connection, selected.Connection)
        connection.execute("create table probe (id integer primary key)")
        connection.execute("begin immediate")
        assert connection.in_transaction
        connection.execute("insert into probe values (1)")
        with pytest.raises(selected.IntegrityError):
            connection.execute("insert into probe values (1)")
        _rollback(connection)
        assert not connection.in_transaction
        assert connection.execute("select count(*) from probe").fetchone() == (0,)
        with pytest.raises(selected.OperationalError):
            connection.execute("select * from absent")
        connection.row_factory = selected.Row
        assert isinstance(connection.execute("select 1 as value").fetchone(), selected.Row)
        connection.row_factory = None
        connection.set_authorizer(lambda *_: selected.SQLITE_DENY)
        with pytest.raises(selected.DatabaseError):
            connection.execute("select 42")
        connection.set_authorizer(None)
        connection.set_progress_handler(lambda: 1, 1)
        with pytest.raises(selected.OperationalError, match="interrupt"):
            connection.execute(
                "with recursive numbers(n) as (values(1) union all "
                "select n+1 from numbers where n<10000) select sum(n) from numbers"
            ).fetchone()
        connection.set_progress_handler(None, 0)
        with closing(selected.connect(":memory:")) as backup:
            connection.backup(backup)
            assert backup.execute("select count(*) from probe").fetchone() == (0,)


def test_real_busy_codes_and_integrity_mapping(driver, project_tmp):
    ledger = GeminiCallLedger(
        project_tmp,
        ".tmp/busy.sqlite3",
        sqlite_policy=driver.policy,
        busy_timeout_ms=1000,
        image_edit_limit=5,
        planner_limit=6,
    )
    with ledger._connection() as blocker, ledger._connection() as blocked:
        blocked.execute("pragma busy_timeout=10")
        blocker.execute("begin immediate")
        try:
            with pytest.raises(driver.OperationalError) as failure:
                blocked.execute("begin immediate")
            assert driver.is_busy(failure.value)
            assert ledger._is_sqlite_busy(failure.value)
            with pytest.raises(driver.OperationalError) as other:
                blocked.execute("select * from absent")
            assert not driver.is_busy(other.value)
        finally:
            blocker.execute("rollback")
    # Duplicate immutable commit token hits the actual store translation handler.
    store = KnowledgeStore(
        project_tmp,
        "knowledge.sqlite3",
        "blobs",
        store_limits().model_copy(update={"sqlite_policy": driver.policy}),
    )
    with store._connection() as connection:
        with pytest.raises(KnowledgeStoreError, match="conflict") as failure:
            store._insert_initial_commit_token(connection, 0)
        assert isinstance(failure.value.__cause__, driver.IntegrityError)
    with ledger._connection() as connection:
        connection.execute("begin immediate")
        generation = connection.execute(
            "select commit_generation from gemini_call_ledger_meta"
        ).fetchone()[0]
        connection.execute(
            "insert into gemini_call_ledger_commit_tokens values (?, ?)", (generation + 1, "a" * 32)
        )
        try:
            with pytest.raises(GeminiCallLedgerError, match="reused") as failure:
                ledger._commit_write(connection)
            assert isinstance(failure.value.__cause__, driver.IntegrityError)
        finally:
            connection.execute("rollback")


def test_retrieval_progress_cancellation_is_translated(
    driver: SqliteDriver, project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = retrieval_settings(project_tmp).model_copy(update={"sqlite_policy": driver.policy})
    records = tuple(record(f"r-{i}", "pilot insignia", (1.0, 0.0, 0.0)) for i in range(1200))
    snapshot = build_retrieval_snapshot(settings, records)
    retriever = HybridReferenceRetriever(settings)
    retriever.activate(snapshot)
    active = retriever._require_active()
    connection = active.lexical.connection
    cancel = threading.Event()

    def install_progress(handler: Callable[[], int] | None, opcodes: int) -> None:
        if handler is None:
            connection.set_progress_handler(None, opcodes)
            return

        def cancel_in_vm() -> int:
            cancel.set()
            return handler()

        connection.set_progress_handler(cancel_in_vm, opcodes)

    # Forward SQL to the selected driver and inject cancellation only inside its real VM.
    progress_double = SimpleNamespace(
        execute=connection.execute, set_progress_handler=install_progress
    )
    with monkeypatch.context() as patch:
        patch.setattr(active.lexical, "connection", progress_double)
        with pytest.raises(HybridRetrievalError, match="cancelled"):
            retriever._lexical_scores_cancellable(active, "insignia", cancel, time.monotonic() + 5)
    assert cancel.is_set()
    assert not active.lexical.in_use
    assert not list(settings.snapshot_path.parent.glob("*.tmp"))


def _wal_worker(path, name, start, output):
    assert Path(image_correction.__file__).resolve().parent == SOURCE.resolve()
    driver = SqliteDriver(policy(name))
    try:
        with closing(driver.connect(path, isolation_level=None, timeout=2)) as connection:
            assert start.wait(5)
            for number in range(30):
                connection.execute("begin immediate")
                connection.execute("insert into writes values (?, ?)", (name, number))
                connection.execute("commit")
                connection.execute("pragma wal_checkpoint(passive)").fetchone()
            output.put((name, driver.identity.as_dict(), None))
    except BaseException as error:
        output.put((name, None, repr(error)))


def test_mixed_driver_two_process_same_file_wal(project_tmp):
    context = multiprocessing.get_context("spawn")
    path = project_tmp / "mixed.sqlite3"
    driver = SqliteDriver(policy("pysqlite3"))
    with closing(driver.connect(path, isolation_level=None)) as keeper:
        assert keeper.execute("pragma journal_mode=wal").fetchone() == ("wal",)
        keeper.execute("create table writes (driver text, n integer, primary key(driver,n))")
        start = context.Event()
        output = context.Queue()
        workers = [
            context.Process(target=_wal_worker, args=(str(path), name, start, output))
            for name in ("stdlib", "pysqlite3")
        ]
        try:
            for worker in workers:
                worker.start()
            start.set()
            rows = [output.get(timeout=20) for _ in workers]
            for worker in workers:
                worker.join(5)
                assert worker.exitcode == 0
            assert all(row[2] is None for row in rows), rows
            assert {row[1]["driver"] for row in rows} == {"stdlib", "pysqlite3"}
            assert keeper.execute("select count(*) from writes").fetchone() == (60,)
            assert keeper.execute("pragma integrity_check").fetchone() == ("ok",)
            keeper.execute("pragma wal_checkpoint(truncate)")
        finally:
            for worker in workers:
                if worker.is_alive():
                    worker.terminate()
                if worker.pid is not None:
                    worker.join(5)
            output.close()
            output.join_thread()


@pytest.mark.parametrize("fault", ["busy", "integrity", "progress"])
def test_smoke_sql_helpers_translate_selected_exceptions(driver, fault, project_tmp, monkeypatch):
    from types import SimpleNamespace

    from image_correction import gemini_reference_smoke as smoke

    ledger = GeminiCallLedger(
        project_tmp,
        ".tmp/smoke.sqlite3",
        sqlite_policy=driver.policy,
        reference_evidence_limit=6,
        image_edit_limit=5,
        planner_limit=6,
        busy_timeout_ms=5_000,
    )
    resolved = SimpleNamespace(
        settings=SimpleNamespace(
            requirement_planner=SimpleNamespace(
                sqlite_policy=driver.policy, gemini_ledger_busy_timeout_ms=10
            )
        )
    )
    monkeypatch.setattr(smoke, "_canonical_ledger_path", lambda _: ledger.path)
    assert smoke._ledger_rows(resolved)[0] == ledger.instance_id
    if fault == "integrity":
        assert smoke._experiment_grant(resolved, {}) == smoke._canonical_sha256({})
        with pytest.raises(smoke.GeminiReferenceError) as failure:
            smoke._experiment_grant(resolved, {})
        assert isinstance(failure.value.__cause__, driver.IntegrityError)
        assert smoke._experiment_grant(resolved, None) == smoke._canonical_sha256({})
    elif fault == "busy":
        with ledger._connection() as connection:
            connection.execute("begin immediate")
            try:
                with pytest.raises(smoke.GeminiReferenceError) as failure:
                    smoke._experiment_grant(resolved, {})
                assert driver.is_busy(failure.value.__cause__)
            finally:
                connection.execute("rollback")
        assert smoke._experiment_grant(resolved, {}) == smoke._canonical_sha256({})
    else:
        original = driver.connect

        def interrupted(*args, **kwargs):
            connection = original(*args, **kwargs)
            connection.set_progress_handler(lambda: 1, 1)
            return connection

        monkeypatch.setattr(driver, "connect", interrupted)
        monkeypatch.setattr(smoke, "SqliteDriver", lambda _: driver)
        with pytest.raises(smoke.GeminiReferenceError) as failure:
            smoke._ledger_rows(resolved)
        assert isinstance(failure.value.__cause__, driver.OperationalError)


def test_knowledge_constraint_conflict_rolls_back(driver, project_tmp):
    from image_correction.knowledge_store import KnowledgeConflictError
    from tests.unit.test_knowledge_store import publisher_record

    store = KnowledgeStore(
        project_tmp,
        "constraint.sqlite3",
        "constraint-blobs",
        store_limits().model_copy(update={"sqlite_policy": driver.policy}),
    )
    with store._connection() as connection:
        connection.execute(
            "create trigger test_reject before insert on knowledge_records "
            "begin select raise(abort, 'test conflict'); end"
        )
    with pytest.raises(KnowledgeConflictError) as failure:
        store.create_version(
            publisher_record("publisher-1", "publisher-v1"),
            actor_id="curator-1",
            idempotency_key="write-1",
            expected_version_id=None,
        )
    assert isinstance(failure.value.__cause__, driver.IntegrityError)
    with store._connection() as connection:
        assert not connection.in_transaction
        assert connection.execute("select count(*) from knowledge_records").fetchone() == (0,)


def test_health_reports_measured_store_engine(driver, project_tmp):
    from tests.unit.test_knowledge_api import _client

    store = KnowledgeStore(
        project_tmp,
        "health.sqlite3",
        "health-blobs",
        store_limits().model_copy(update={"sqlite_policy": driver.policy}),
    )
    with _client(store) as client:
        response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["sqlite"] == store.sqlite_identity.as_dict()
    assert response.json()["status"] == (
        "degraded" if driver.policy.accepted_risk is not None else "alive"
    )


def test_health_runtime_failure_is_structured(driver, project_tmp, monkeypatch):
    from tests.unit.test_knowledge_api import _client

    store = KnowledgeStore(
        project_tmp,
        "health-failure.sqlite3",
        "health-failure-blobs",
        store_limits().model_copy(update={"sqlite_policy": driver.policy}),
    )

    def unavailable():
        raise SqliteSetupError("simulated engine failure")

    monkeypatch.setattr(KnowledgeStore, "sqlite_engine_identity", property(lambda _: unavailable()))
    with _client(store) as client:
        response = client.get("/health")
    assert response.status_code == 503
    assert response.json()["reason"] == "sqlite_runtime_unavailable"


def test_lowering_minimum_does_not_disable_fix_gate():
    from types import SimpleNamespace

    selected = SqliteDriver(SqlitePolicy("pysqlite3", "3.0.0", None))
    # Labelled SQL-result double: tests the floor independently of CI's stdlib version.
    connection = SimpleNamespace(
        execute=lambda _: SimpleNamespace(fetchone=lambda: ("3.49.1", "test source"))
    )
    with pytest.raises(SqliteSetupError, match="WAL-reset fix"):
        selected.connection_identity(connection)


def test_runtime_evidence_is_complete_and_consistent(driver):
    from image_correction.config import SqliteRuntimeIdentity

    identity = driver.identity.as_dict()
    assert SqliteRuntimeIdentity.model_validate(identity).model_dump(mode="json") == identity
    for key in identity:
        incomplete = dict(identity)
        del incomplete[key]
        with pytest.raises(ValidationError):
            SqliteRuntimeIdentity.model_validate(incomplete)
    with pytest.raises(ValidationError):
        SqliteRuntimeIdentity.model_validate({**identity, "extra": "untrusted"})
    with pytest.raises(ValidationError):
        SqliteRuntimeIdentity.model_validate(
            {**identity, "wal_reset_fixed": not identity["wal_reset_fixed"]}
        )


@pytest.mark.parametrize("owner", ["knowledge", "ledger"])
def test_store_binding_progress_interrupt_is_translated(driver, owner, project_tmp):
    if owner == "knowledge":
        store = KnowledgeStore(
            project_tmp,
            "progress.sqlite3",
            "progress-blobs",
            store_limits().model_copy(update={"sqlite_policy": driver.policy}),
        )
        check = store._validate_database_binding
        expected = KnowledgeStoreError
    else:
        store = GeminiCallLedger(
            project_tmp,
            ".tmp/progress.sqlite3",
            sqlite_policy=driver.policy,
            image_edit_limit=5,
            planner_limit=6,
            busy_timeout_ms=5_000,
        )

        def check(connection):
            return store._validate_open_database(connection, pre_connect=None)

        expected = GeminiCallLedgerError
    connection = store._connect()
    try:
        connection.set_progress_handler(lambda: 1, 1)
        with pytest.raises(expected):
            check(connection)
    finally:
        connection.set_progress_handler(None, 0)
        connection.close()


def test_threaded_busy_wait_allows_lock_holder_to_finish(driver, project_tmp):
    from concurrent.futures import ThreadPoolExecutor

    path = project_tmp / "threaded.sqlite3"
    with closing(driver.connect(path)) as connection:
        connection.execute("pragma journal_mode=wal")
        connection.execute("create table writes (value integer)")
    locked = threading.Event()
    waiting = threading.Event()
    release = threading.Event()

    def holder():
        with closing(driver.connect(path, isolation_level=None, timeout=1.0)) as connection:
            connection.execute("begin immediate")
            locked.set()
            assert release.wait(3)
            connection.execute("insert into writes values (1)")
            connection.execute("commit")

    def waiter():
        assert locked.wait(3)
        with closing(driver.connect(path, isolation_level=None, timeout=1.0)) as connection:
            waiting.set()
            connection.execute("begin immediate")
            connection.execute("insert into writes values (2)")
            connection.execute("commit")

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(holder)
        second = pool.submit(waiter)
        try:
            assert waiting.wait(3)
            time.sleep(0.05)
        finally:
            release.set()
        first.result(timeout=3)
        second.result(timeout=3)
    with closing(driver.connect(path)) as connection:
        assert connection.execute("select count(*) from writes").fetchone() == (2,)


@pytest.mark.parametrize("location", ["prefix", "distribution", "native", "stdlib"])
def test_driver_origin_gates(location, monkeypatch, project_tmp):
    from types import SimpleNamespace

    import image_correction.sqlite_driver as module

    name = "stdlib" if location == "stdlib" else "pysqlite3"
    if location == "prefix":
        monkeypatch.setattr(sys, "prefix", str(project_tmp / "other-environment"))
    elif location == "distribution":
        distribution = importlib.metadata.distribution("pysqlite3")
        monkeypatch.setattr(
            module.importlib.metadata,
            "distribution",
            lambda _: SimpleNamespace(
                version=distribution.version,
                locate_file=lambda _: project_tmp / "untrusted/dbapi2.py",
            ),
        )
    elif location == "native":
        native = importlib.import_module("pysqlite3._sqlite3")
        monkeypatch.setattr(native, "__file__", str(project_tmp / "untrusted/native.pyd"))
    else:
        native = importlib.import_module("sqlite3")
        monkeypatch.setattr(native, "__file__", str(project_tmp / "untrusted/__init__.py"))
    with pytest.raises(SqliteSetupError, match="outside"):
        SqliteDriver(policy(name))


def test_file_connection_identity_rechecked_and_closed(driver, monkeypatch, project_tmp):
    from dataclasses import replace

    connection = driver.module.connect(str(project_tmp / "changed.sqlite3"))
    monkeypatch.setattr(driver.module, "connect", lambda *_a, **_k: connection)
    monkeypatch.setattr(
        driver,
        "connection_identity",
        lambda _: replace(driver.identity, sqlite_source_id="different engine"),
    )
    try:
        with pytest.raises(SqliteSetupError, match="changed after qualification"):
            driver.connect(str(project_tmp / "changed.sqlite3"))
        with pytest.raises(driver.ProgrammingError, match="closed"):
            connection.execute("select 1")
    finally:
        connection.close()


@given(st.tuples(st.integers(0, 999), st.integers(0, 999), st.integers(0, 999)), st.integers(0, 2))
def test_version_rejects_noncanonical_leading_zeros(parts, index):
    canonical = [str(part) for part in parts]
    assert sqlite_version_tuple(".".join(canonical)) == parts
    canonical[index] = "0" + canonical[index]
    with pytest.raises(ValueError):
        sqlite_version_tuple(".".join(canonical))


@given(st.text(max_size=1050))
def test_risk_reason_visible_allowlist(text):
    # Independent public-contract oracle: string.printable also contains whitespace
    # controls, which are excluded explicitly by the allowed alphabet below.
    import string

    allowed = set(string.ascii_letters + string.digits + string.punctuation + " ")
    if set(text) <= allowed and text.strip(" ") and len(text) <= 1024:
        assert SqlitePolicy("stdlib", "3.51.3", text).accepted_risk == text
    else:
        with pytest.raises(ValueError):
            SqlitePolicy("stdlib", "3.51.3", text)


@given(
    st.text(
        alphabet=[
            " ",
            "\t",
            "\n",
            "\u200b",
            "\ufeff",
            "\u3164",
            "\u2800",
            "\u115f",
            "\u1160",
            "\u00ad",
            "\u034f",
            "\u2060",
            "\uffa0",
            "\u2028",
        ],
        min_size=1,
        max_size=40,
    )
)
def test_invisible_only_risk_reason_refused(text):
    with pytest.raises(ValueError):
        SqlitePolicy("stdlib", "3.51.3", text)


def test_health_after_rollback_does_not_signal_restart(driver, project_tmp, monkeypatch):
    from tests.unit.test_knowledge_api import _client
    from tests.unit.test_knowledge_store import publisher_record

    limits = store_limits().model_copy(update={"sqlite_policy": driver.policy})
    store = KnowledgeStore(project_tmp, "health-rollback.sqlite3", "blobs", limits)

    def publish(index):
        store.create_version(
            publisher_record(f"publisher-{index}", f"version-{index}"),
            actor_id="curator",
            idempotency_key=f"publish-{index}",
            expected_version_id=None,
        )

    publish(1)
    backup = project_tmp / "old.sqlite3"
    with (
        closing(driver.connect(str(store.database_path))) as source,
        closing(driver.connect(str(backup))) as destination,
    ):
        source.backup(destination)
    publish(2)
    with (
        closing(driver.connect(str(backup))) as source,
        closing(driver.connect(str(store.database_path))) as destination,
    ):
        source.backup(destination)
    with pytest.raises(KnowledgeStoreError, match="generation rolled back"):
        store.get_current("publisher-2")

    def forbidden():
        pytest.fail("health must not open a connection after rollback")

    original_connect = store._connect
    monkeypatch.setattr(store, "_connect", forbidden)
    with _client(store) as client:
        response = client.get("/health")
    monkeypatch.setattr(store, "_connect", original_connect)
    assert response.status_code == 200
    assert response.json()["sqlite"] == driver.identity.as_dict()
    # The original instance remains poisoned; health does not suggest the restart
    # that would adopt the rolled-back generation and forget the lost commit.
    with pytest.raises(KnowledgeStoreError, match="generation rolled back"):
        store.get_current("publisher-2")
    restarted = KnowledgeStore(project_tmp, "health-rollback.sqlite3", "blobs", limits)
    assert restarted.get_current("publisher-2") is None


def test_health_held_read_slot_opens_no_connection(driver, project_tmp, monkeypatch):
    from tests.unit.test_knowledge_api import _client

    store = KnowledgeStore(
        project_tmp,
        "held.sqlite3",
        "blobs",
        store_limits(
            max_read_connections=1,
        ).model_copy(update={"sqlite_policy": driver.policy}),
    )
    with store.read_snapshot():
        with pytest.raises(KnowledgeStoreError, match="saturated"):
            store.get_current("absent")

        def forbidden():
            pytest.fail("health bypassed the held read slot with another connection")

        monkeypatch.setattr(store, "_connect", forbidden)
        with _client(store) as client:
            response = client.get("/health")
        assert response.status_code == 200
        assert response.json()["sqlite"] == driver.identity.as_dict()


def test_profile_inventory_ignores_local_files(monkeypatch, project_tmp):
    # No local profile is created or edited: a filesystem scan is forbidden outright.
    def forbidden(*_a, **_k):
        pytest.fail("profile policy test must use tracked paths")

    monkeypatch.setattr(Path, "rglob", forbidden)
    test_profile_policy_and_override(project_tmp)


def test_import_chokepoint_scans_scripts(project_tmp, monkeypatch):
    source = project_tmp / "src/image_correction"
    source.mkdir(parents=True)
    (source / "correction_jobs.py").write_text("import sqlite3\n", encoding="utf-8")
    (source / "sqlite_driver.py").write_text("import importlib\n", encoding="utf-8")
    scripts = project_tmp / "scripts"
    scripts.mkdir()
    (scripts / "probe.py").write_text(
        'from importlib.util import find_spec as load; load("sqlite3")\n',
        encoding="utf-8",
    )
    monkeypatch.setitem(test_driver_import_chokepoint.__globals__, "ROOT", project_tmp)
    monkeypatch.setitem(test_driver_import_chokepoint.__globals__, "SOURCE", source)
    with pytest.raises(AssertionError, match=r"scripts/probe\.py"):
        test_driver_import_chokepoint()


# The generator inserts an independently classified forbidden character at every
# possible position in printable text; it never uses the production predicate.
@given(
    st.text(
        alphabet="abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 !?", max_size=40
    ),
    st.characters(min_codepoint=127) | st.characters(max_codepoint=31),
    st.integers(min_value=0, max_value=40),
)
def test_mixed_disallowed_risk_reason_refused(text, forbidden, index):
    position = min(index, len(text))
    reason = text[:position] + forbidden + text[position:] + " reviewed reason"
    with pytest.raises(ValueError):
        SqlitePolicy("stdlib", "999.0.0", reason)
    with pytest.raises(ValidationError):
        SqliteSettings(
            sqlite_driver="stdlib",
            sqlite_minimum_version="999.0.0",
            sqlite_accepted_risk=reason,
        )


@pytest.mark.parametrize(
    "character",
    [
        "\u200b",
        "\u202e",
        "\u2066",
        "\x00",
        "\x1b",
        "\u0301",
        "\u034f",
        "\ue000",
        "\ud800",
        "\u2028",
        "\u2029",
        "\ufeff",
        "\u3164",
        "\u2800",
        "\u115f",
        "\u1160",
        "\u00ad",
        "\uffa0",
    ],
)
def test_risk_reason_mixed_invisible_probe_refused(character):
    with pytest.raises(ValueError):
        SqlitePolicy("stdlib", "999.0.0", "review" + character + " reason")


def test_only_validated_risk_reason_serializes(driver, project_tmp):
    from image_correction.config import SqliteRuntimeIdentity
    from tests.unit.test_knowledge_api import _client

    accepted = SqlitePolicy(driver.policy.driver, "999.0.0", "Reviewed CPU legacy risk")
    selected = SqliteDriver(accepted)
    identity = SqliteRuntimeIdentity.model_validate(selected.identity.as_dict())
    assert identity.model_dump(mode="json")["accepted_risk"] == accepted.accepted_risk
    store = KnowledgeStore(
        project_tmp,
        "reason.sqlite3",
        "blobs",
        store_limits().model_copy(update={"sqlite_policy": accepted}),
    )
    with _client(store) as client:
        body = client.get("/health").json()
    assert body["status"] == "degraded"
    assert body["sqlite"]["accepted_risk"] == accepted.accepted_risk
    forged = selected.identity.as_dict() | {"accepted_risk": "review\u202e reason"}
    with pytest.raises(ValidationError):
        SqliteRuntimeIdentity.model_validate(forged)


@pytest.mark.parametrize("reason", [" reviewed reason ", "!", "A" * 1024])
def test_risk_reason_preserved_verbatim_in_config_and_evidence(reason):
    from image_correction.config import SqliteRuntimeIdentity

    configured = SqliteSettings(
        sqlite_driver="stdlib", sqlite_minimum_version="999.0.0", sqlite_accepted_risk=reason
    )
    assert configured.sqlite_accepted_risk == reason
    identity = SqliteDriver(configured.sqlite_policy).identity.as_dict()
    assert SqliteRuntimeIdentity.model_validate(identity).accepted_risk == reason


@pytest.mark.parametrize("reason", [" " * 1024, "A" * 1025, "\tReviewed", "Reviewed\n"])
def test_risk_reason_bounds_and_edge_controls_refused(reason):
    with pytest.raises(ValueError):
        SqlitePolicy("stdlib", "3.51.3", reason)
    with pytest.raises(ValidationError):
        SqliteSettings(
            sqlite_driver="stdlib", sqlite_minimum_version="3.51.3", sqlite_accepted_risk=reason
        )
