"""Explicit SQLite DB-API selection and measured, pre-file runtime qualification.

No native driver is imported at module load and no sys.modules alias is changed.
"""

from __future__ import annotations

import importlib
import importlib.metadata
import re
import stat
import sys
import sysconfig
import warnings
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Literal

SqliteConnection = Any
SqliteDriverName = Literal["stdlib", "pysqlite3"]
# Safety-bound: upstream WAL-reset fixes; only the named backport branches qualify.
WAL_RESET_FIXED_VERSION = (3, 51, 3)
WAL_RESET_BACKPORTS = ((3, 44, 6), (3, 50, 7))
# Protocol-bound: SQLite extended result codes carry the primary code in the low byte.
SQLITE_PRIMARY_CODE_MASK = 0xFF


class SqliteSetupError(RuntimeError):
    """The explicitly selected SQLite runtime is unavailable or unqualified."""


class SqliteLedgerFileError(OSError):
    """The database could be opened under more than one journal and WAL pathname."""


def sqlite_ledger_file_identity(path: Path) -> tuple[int, int]:
    metadata = path.stat()
    # SQLite derives journal and WAL names from the path. A hard link gives one
    # database inode another name that can bypass its recovery history.
    if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
        raise SqliteLedgerFileError("SQLite ledger must be a single-link regular file")
    return metadata.st_dev, metadata.st_ino


def sqlite_version_tuple(value: str) -> tuple[int, int, int]:
    if (
        not isinstance(value, str)
        or re.fullmatch(r"(0|[1-9][0-9]{0,2})\.(0|[1-9][0-9]{0,2})\.(0|[1-9][0-9]{0,2})", value)
        is None
    ):
        raise ValueError("SQLite version must be a numeric major.minor.patch triplet")
    major, minor, patch = (int(part) for part in value.split("."))
    return major, minor, patch


def wal_reset_fixed(version: tuple[int, int, int]) -> bool:
    return version >= WAL_RESET_FIXED_VERSION or any(
        version[:2] == floor[:2] and version >= floor for floor in WAL_RESET_BACKPORTS
    )


@dataclass(frozen=True)
class SqlitePolicy:
    driver: SqliteDriverName
    minimum_version: str
    accepted_risk: str | None

    def __post_init__(self) -> None:
        if self.driver not in ("stdlib", "pysqlite3"):
            raise ValueError("SQLite driver must be stdlib or pysqlite3")
        sqlite_version_tuple(self.minimum_version)
        if self.accepted_risk is not None and (
            not isinstance(self.accepted_risk, str)
            # Safety-bound: reject every code point outside printable ASCII, including
            # invisible characters mixed into an otherwise visible reason.
            or not all(" " <= char <= "~" for char in self.accepted_risk)
            or not self.accepted_risk.strip(" ")
            or len(self.accepted_risk) > 1024
        ):
            raise ValueError(
                "SQLite accepted risk must be null or printable ASCII text with "
                "at least one non-space character and at most 1024 characters"
            )


@dataclass(frozen=True)
class SqliteIdentity:
    driver: SqliteDriverName
    module_version: str
    distribution_version: str
    sqlite_version: str
    sqlite_source_id: str
    minimum_version: str
    wal_reset_fixed: bool
    accepted_risk: str | None

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


class SqliteDriver:
    """Own the selected module's types, constants and connection factory."""

    Error: type[Exception]
    Warning: type[Exception]
    InterfaceError: type[Exception]
    DatabaseError: type[Exception]
    DataError: type[Exception]
    OperationalError: type[Exception]
    IntegrityError: type[Exception]
    InternalError: type[Exception]
    ProgrammingError: type[Exception]
    NotSupportedError: type[Exception]

    def __init__(self, policy: SqlitePolicy) -> None:
        if not isinstance(policy, SqlitePolicy):
            raise ValueError("SQLite driver requires an explicit validated policy")
        self.policy = policy
        name = "sqlite3" if policy.driver == "stdlib" else "pysqlite3.dbapi2"
        try:
            self.module = importlib.import_module(name)
            if policy.driver == "pysqlite3":
                distribution = importlib.metadata.distribution("pysqlite3")
                expected = Path(str(distribution.locate_file("pysqlite3/dbapi2.py"))).resolve()
                if Path(
                    self.module.__file__ or ""
                ).resolve() != expected or not expected.is_relative_to(Path(sys.prefix).resolve()):
                    raise SqliteSetupError(
                        "selected pysqlite3 is outside the active project environment"
                    )
                native = importlib.import_module("pysqlite3._sqlite3")
                if Path(native.__file__ or "").resolve().parent != expected.parent:
                    raise SqliteSetupError(
                        "selected pysqlite3 native module is outside its installed distribution"
                    )
                self.distribution_version = distribution.version
            else:
                expected = Path(sysconfig.get_path("stdlib")) / "sqlite3" / "__init__.py"
                if Path(self.module.__file__ or "").resolve() != expected.resolve():
                    raise SqliteSetupError(
                        "selected stdlib SQLite module is outside this interpreter"
                    )
                self.distribution_version = sys.version.split()[0]
        except (ImportError, OSError, importlib.metadata.PackageNotFoundError) as error:
            raise SqliteSetupError(
                f"selected SQLite driver {policy.driver} is unavailable; "
                "install its approved project-local runtime"
            ) from error
        # CPython 3.12 deprecates the DB-API wrapper version; retain it as provenance.
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            self.module_version = str(self.module.version)
        for attribute in (
            "Warning",
            "Error",
            "InterfaceError",
            "DatabaseError",
            "DataError",
            "OperationalError",
            "IntegrityError",
            "InternalError",
            "ProgrammingError",
            "NotSupportedError",
        ):
            setattr(self, attribute, getattr(self.module, attribute))
        self.Connection = self.module.Connection
        self.Cursor = self.module.Cursor
        self.Row = self.module.Row
        # Capture *all* DB-API SQLite constants, including authorizer/progress result codes.
        for attribute in dir(self.module):
            if attribute.startswith("SQLITE_") or attribute.startswith("PARSE_"):
                setattr(self, attribute, getattr(self.module, attribute))
        self.SQLITE_BUSY: int = self.module.SQLITE_BUSY
        # A real private connection qualifies the engine before touching a store path.
        try:
            probe = self.module.connect(":memory:")
            try:
                self.identity = self.connection_identity(probe)
            finally:
                probe.close()
        except self.Error as error:
            raise SqliteSetupError(
                f"selected SQLite driver {policy.driver} could not be qualified"
            ) from error

    def connection_identity(self, connection: SqliteConnection) -> SqliteIdentity:
        row = connection.execute("SELECT sqlite_version(), sqlite_source_id()").fetchone()
        if (
            row is None
            or len(row) != 2
            or not all(isinstance(value, str) and value for value in row)
        ):
            raise SqliteSetupError("SQLite live engine identity is unavailable")
        try:
            version = sqlite_version_tuple(row[0])
        except ValueError as error:
            raise SqliteSetupError("SQLite live engine version is malformed") from error
        fixed = wal_reset_fixed(version)
        minimum = sqlite_version_tuple(self.policy.minimum_version)
        if (version < minimum or not fixed) and self.policy.accepted_risk is None:
            raise SqliteSetupError(
                f"selected SQLite driver {self.policy.driver} runs {row[0]}; requires minimum "
                f"{self.policy.minimum_version} and the WAL-reset fix, "
                "or an explicit accepted-risk reason"
            )
        return SqliteIdentity(
            driver=self.policy.driver,
            module_version=self.module_version,
            distribution_version=self.distribution_version,
            sqlite_version=row[0],
            sqlite_source_id=row[1],
            minimum_version=self.policy.minimum_version,
            wal_reset_fixed=fixed,
            accepted_risk=self.policy.accepted_risk,
        )

    def connect(self, *args: Any, **kwargs: Any) -> SqliteConnection:
        connection: SqliteConnection = self.module.connect(*args, **kwargs)
        try:
            identity = self.connection_identity(connection)
            if identity != self.identity:
                raise SqliteSetupError("SQLite live engine identity changed after qualification")
        except BaseException:
            connection.close()
            raise
        return connection

    def is_busy(self, error: BaseException) -> bool:
        code = getattr(error, "sqlite_errorcode", None)
        return (
            isinstance(error, self.OperationalError)
            and type(code) is int
            and code & SQLITE_PRIMARY_CODE_MASK == self.SQLITE_BUSY
        )
