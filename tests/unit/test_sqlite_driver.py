"""CPU live driver selection, DB-API compatibility and bounded mixed-WAL probes."""

from __future__ import annotations

import ast
import importlib
import multiprocessing
import sys
import threading
import time
from contextlib import closing
from pathlib import Path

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


def test_driver_import_chokepoint():
    exceptions = {"sqlite_driver.py", "correction_jobs.py"}  # Temporary part-2 exception.
    found = set()
    for path in SOURCE.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            elif (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr in ("import_module", "__import__")
            ) or (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "__import__"
            ):
                names = (
                    [node.args[0].value]
                    if node.args and isinstance(node.args[0], ast.Constant)
                    else []
                )
            if any(name.split(".")[0] in ("sqlite3", "pysqlite3") for name in names):
                module_path = path.relative_to(SOURCE).as_posix()
                found.add(module_path)
                assert module_path in exceptions, (module_path, node.lineno)
    assert "correction_jobs.py" in found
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
        GeminiCallLedger(project_tmp, ".tmp/no.sqlite3", sqlite_policy=policy("pysqlite3"))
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
    for profile in (ROOT / "configs").rglob("*.yaml"):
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
            project_tmp, ".tmp/ledger.sqlite3", sqlite_policy=driver.policy, busy_timeout_ms=25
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
        project_tmp, ".tmp/busy.sqlite3", sqlite_policy=driver.policy, busy_timeout_ms=1000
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


def test_retrieval_progress_cancellation_is_translated(driver, project_tmp, monkeypatch):
    settings = retrieval_settings(project_tmp).model_copy(update={"sqlite_policy": driver.policy})
    records = tuple(record(f"r-{i}", "pilot insignia", (1.0, 0.0, 0.0)) for i in range(1200))
    snapshot = build_retrieval_snapshot(settings, records)
    retriever = HybridReferenceRetriever(settings)
    cancel = threading.Event()
    original = retriever._sqlite.connect

    def connect(*args, **kwargs):
        connection = original(*args, **kwargs)
        cancel.set()  # Arrives after snapshot file verification, before the SQL VM.
        return connection

    monkeypatch.setattr(retriever._sqlite, "connect", connect)
    with pytest.raises(HybridRetrievalError, match="cancelled"):
        retriever._lexical_scores_cancellable(snapshot, "insignia", cancel, time.monotonic() + 5)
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
        project_tmp, ".tmp/smoke.sqlite3", sqlite_policy=driver.policy, reference_evidence_limit=6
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

    monkeypatch.setattr(store, "_connect", unavailable)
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
        store = GeminiCallLedger(project_tmp, ".tmp/progress.sqlite3", sqlite_policy=driver.policy)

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
