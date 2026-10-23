"""R3-Q2-EDITOR (decision 449): the source scope is computed once per process."""

from __future__ import annotations

import ast
import hashlib
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from image_correction import image_generation as generation
from image_correction.image_generation import GenerationError, json_digest
from image_correction.language_tables import language_data_bindings


@pytest.fixture(autouse=True)
def fresh_scope() -> Iterator[None]:
    generation.reset_source_scope_for_tests()
    yield
    generation.reset_source_scope_for_tests()


def _original_digest(files: tuple[Path, ...]) -> str:
    """The pre-decision-449 algorithm, kept verbatim as the reference."""

    return json_digest(
        {
            **{path.stem: hashlib.sha256(path.read_bytes()).hexdigest() for path in files},
            **language_data_bindings(path.name for path in files),
        }
    )


def test_frozen_digest_and_files_equal_the_uncached_walk() -> None:
    walked = generation._walk_implementation_files()
    assert generation.implementation_files() == walked
    assert generation.implementation_digest() == _original_digest(walked)
    # The second call serves the frozen value and still equals the reference.
    assert generation.implementation_digest() == _original_digest(walked)


def test_scope_is_walked_and_hashed_once_across_many_calls(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    walks: list[int] = []
    real = generation._walk_implementation_files
    monkeypatch.setattr(generation, "_walk_implementation_files", lambda: walks.append(1) or real())
    parses: list[int] = []
    real_parse = ast.parse
    monkeypatch.setattr(
        generation.ast, "parse", lambda *a, **k: parses.append(1) or real_parse(*a, **k)
    )
    first = generation.implementation_digest()
    parsed_at_startup = len(parses)
    assert parsed_at_startup > 0
    for _ in range(20):
        assert generation.implementation_digest() == first
        generation.implementation_files()
    assert walks == [1]
    assert len(parses) == parsed_at_startup


def test_frozen_digest_serves_without_rereading_any_source_file(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first = generation.implementation_digest()
    reads: list[Path] = []
    real_read = Path.read_bytes
    monkeypatch.setattr(Path, "read_bytes", lambda self: reads.append(self) or real_read(self))
    assert generation.implementation_digest() == first
    assert reads == []


def test_freeze_source_scope_computes_the_scope_once_at_the_call() -> None:
    assert generation._frozen_scope is None
    generation.freeze_source_scope()
    frozen = generation._frozen_scope
    assert frozen is not None
    generation.freeze_source_scope()
    assert generation._frozen_scope is frozen
    assert generation.implementation_files() == frozen[0]


def test_freeze_source_scope_fails_closed_and_caches_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def missing() -> tuple[Path, ...]:
        raise GenerationError("generation_scope_missing", 503)

    monkeypatch.setattr(generation, "_walk_implementation_files", missing)
    with pytest.raises(GenerationError):
        generation.freeze_source_scope()
    assert generation._frozen_scope is None


def test_hash_stage_failure_raises_caches_nothing_and_a_retry_succeeds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The walk reads with read_text; only the hash stage uses read_bytes, so this fails the hash.
    real_read = Path.read_bytes
    failures: list[Path] = []

    def flaky(self: Path) -> bytes:
        if not failures:
            failures.append(self)
            raise OSError("simulated read failure")
        return real_read(self)

    monkeypatch.setattr(Path, "read_bytes", flaky)
    with pytest.raises(OSError, match="simulated read failure"):
        generation.implementation_digest()
    assert len(failures) == 1
    assert generation._frozen_scope is None

    walked = generation._walk_implementation_files()
    assert generation.implementation_digest() == _original_digest(walked)
    assert generation._frozen_scope is not None


def test_missing_scope_file_fails_closed_and_is_not_cached(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[int] = []

    def missing() -> tuple[Path, ...]:
        calls.append(1)
        raise GenerationError("generation_scope_missing", 503)

    monkeypatch.setattr(generation, "_walk_implementation_files", missing)
    for expected in (1, 2):
        with pytest.raises(GenerationError) as caught:
            generation.implementation_digest()
        assert caught.value.args[0] == "generation_scope_missing"
        assert len(calls) == expected
    assert generation._frozen_scope is None


def test_walk_failure_on_a_really_missing_module_raises_at_startup(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # The real walk looks next to this module; point it at an empty directory.
    monkeypatch.setattr(generation, "__file__", str(tmp_path / "image_generation.py"))
    with pytest.raises(GenerationError) as caught:
        generation.implementation_files()
    assert caught.value.args[0] == "generation_scope_missing"
    assert generation._frozen_scope is None


def test_concurrent_first_use_walks_once_and_every_thread_sees_one_value(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    walks: list[int] = []
    real = generation._walk_implementation_files

    def slow() -> tuple[Path, ...]:
        walks.append(1)
        time.sleep(0.05)
        return real()

    monkeypatch.setattr(generation, "_walk_implementation_files", slow)
    results: list[tuple[Path, ...]] = []
    barrier = threading.Barrier(8)

    def worker() -> None:
        barrier.wait(timeout=10)
        results.append(generation.implementation_files())

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert len(results) == 8 and len(set(results)) == 1
    assert walks == [1]
