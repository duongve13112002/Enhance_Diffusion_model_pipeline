"""Concept-card runner: generation loop, acceptance, ledger day count and the Haiku plan.

R3-CONCEPT-RETRIEVAL (R-258, R-261). Labelled doubles only: a fake VLM session stands in for
the managed Qwen pool, literal vectors stand in for the embedding cache and a scripted Messages
double stands in for the Anthropic client; no model runs and no network call is made.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import io
import json
import random
import sqlite3
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from zoneinfo import ZoneInfo

import pytest
import yaml
from PIL import Image

from image_correction.claude_client import ClaudeStageClient
from image_correction.claude_settings import ClaudeSettings
from image_correction.concept_cards import (
    FAIL_NO_VALID_RESPONSE,
    REJECT_FOLDED_COLLISION,
    REJECT_SELF_RETRIEVAL,
    ConceptCardSettings,
    card_input_sha256,
    card_response_schema,
    card_user_text,
    load_card_record,
)
from image_correction.config import load_runtime_settings
from image_correction.qwen_client import QwenClientError, parse_single_json_object
from scripts.retrieval_eval import build_concept_cards as cards
from scripts.retrieval_eval import vectors
from scripts.retrieval_eval.store import Concept, StoreError, read_bound
from tests.unit import claude_fixtures

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = ROOT / "configs/evaluation/r3-concept-cards.example.yaml"


def card_settings(**changes: Any) -> ConceptCardSettings:
    raw = yaml.safe_load(EXAMPLE.read_text(encoding="utf-8"))["concept_cards"]
    return ConceptCardSettings.model_validate({**raw, **changes})


def concept(concept_id: str, keyword: str, category: str = "real") -> Concept:
    return Concept(concept_id, keyword, f"About {keyword}.", category, None, category != "real")


def image_bytes(size: tuple[int, int], image_format: str) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, (200, 30, 30)).save(buffer, format=image_format)
    return buffer.getvalue()


class FakeSession:
    """Labelled double of a managed Qwen session: replays scripted outcomes in order."""

    def __init__(self, outcomes: list[Any], calls: list[dict[str, Any]]) -> None:
        self.client = self
        self._outcomes = outcomes
        self._calls = calls

    def __enter__(self) -> FakeSession:
        return self

    def __exit__(self, *_: object) -> None:
        return None

    def request_inline_completion(self, **kwargs: Any) -> Any:
        self._calls.append(kwargs)
        outcome = self._outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return SimpleNamespace(
            content=outcome,
            sha256=hashlib.sha256(outcome.encode()).hexdigest(),
            finish_reason="stop",
        )


class FakeClients:
    def __init__(self, outcomes: list[Any]) -> None:
        self.outcomes = outcomes
        self.calls: list[dict[str, Any]] = []
        self.stages: list[str] = []

    def session(self, *, stage: str) -> FakeSession:
        self.stages.append(stage)
        return FakeSession(self.outcomes, self.calls)


DESCRIPTOR = SimpleNamespace(model_id="qwen35-2b", artifact_revision="f" * 40)


def valid_answer(settings: ConceptCardSettings, captions: int) -> str:
    return json.dumps(
        {
            "names": {language: [f"name {language}"] for language in settings.language_list},
            "captions": [f"Caption {index}." for index in range(captions)],
        }
    )


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    path = tmp_path / "pho_bo"
    path.mkdir()
    (path / "infor.txt").write_text("keyword: Phở bò\n", encoding="utf-8")
    (path / "1.jpg").write_bytes(image_bytes((56, 30), "JPEG"))
    (path / "2.webp").write_bytes(image_bytes((29, 28), "WEBP"))
    (path / "3.png").write_bytes(image_bytes((10, 10), "PNG"))
    return path


def generate(folder: Path, settings: ConceptCardSettings, clients: FakeClients) -> dict[str, Any]:
    return cards._generate_one(
        concept("pho_bo", "Phở bò"),
        folder,
        settings,
        clients,
        DESCRIPTOR,
        owner_run_id="set1",
        max_response_bytes=65536,
        parse=parse_single_json_object,
        client_error=QwenClientError,
    )


def test_generate_one_sends_bounded_images_and_parses_the_card(folder: Path) -> None:
    settings = card_settings(max_captions_per_concept=2)
    clients = FakeClients([valid_answer(settings, 2)])
    row = generate(folder, settings, clients)
    assert row["status"] == "parsed" and row["failure_reason"] is None
    assert row["names"]["vi"] == ["name vi"] and len(row["captions"]) == 2
    assert [image["file"] for image in row["images"]] == ["1.jpg", "2.webp"]
    jpg, webp = row["images"]
    assert jpg["media_type"] == "image/jpeg" and jpg["sent_sha256"] == jpg["source_sha256"]
    # WebP is re-encoded as PNG for stb_image; both hashes are kept.
    assert webp["media_type"] == "image/png" and webp["sent_sha256"] != webp["source_sha256"]
    assert (webp["width"], webp["height"]) == (29, 28)
    (call,) = clients.calls
    assert clients.stages == ["concept_cards"] and call["stage"] == "concept_cards"
    assert call["response_schema"] == card_response_schema(settings, 2)
    assert call["timeout_seconds"] == settings.deadline_seconds
    assert call["system_text"] == settings.prompt_text
    assert call["user_text"] == card_user_text(
        keyword="Phở bò", description="About Phở bò.", settings=settings, image_count=2
    )
    assert [image.label for image in call["images"]] == ["image_1", "image_2"]
    assert row["attempts"][0].keys() == {"response_sha256", "finish_reason", "seconds"}


def test_generate_one_retries_a_bad_answer_within_local_attempts(folder: Path) -> None:
    settings = card_settings(max_captions_per_concept=1, local_attempts=3)
    bad_schema = json.dumps({"names": {}, "captions": ["x"]})
    clients = FakeClients(["not json", bad_schema, valid_answer(settings, 1)])
    row = generate(folder, settings, clients)
    assert row["status"] == "parsed"
    assert [attempt.get("error") for attempt in row["attempts"]] == [
        "parse:invalid_json_structure",
        "parse:invalid_response",
        None,
    ]


def test_generate_one_fails_closed_after_every_attempt_fails(folder: Path) -> None:
    settings = card_settings(max_captions_per_concept=0, local_attempts=2)
    clients = FakeClients([QwenClientError("server_unavailable", "down"), "{}"])
    row = generate(folder, settings, clients)
    assert row["status"] == "failed" and row["failure_reason"] == FAIL_NO_VALID_RESPONSE
    assert row["names"] == {} and row["captions"] == [] and row["images"] == []
    assert [attempt["error"] for attempt in row["attempts"]] == [
        "client:server_unavailable",
        "parse:invalid_response",
    ]


def test_generate_one_does_not_swallow_unexpected_errors(folder: Path) -> None:
    clients = FakeClients([KeyError("bug")])
    with pytest.raises(KeyError):
        generate(folder, card_settings(), clients)


@pytest.mark.parametrize("name", ["4.gif", "notes.md", "sub"])
def test_image_files_refuse_anything_but_plain_images(folder: Path, name: str) -> None:
    if name == "sub":
        (folder / "sub.jpg").mkdir()
    else:
        (folder / name).write_bytes(b"x")
    with pytest.raises(cards.CardRunError):
        cards._image_files(folder)


def write_profile(root: Path, text: str, name: str = "cards.yaml") -> Path:
    (root / "configs").mkdir(exist_ok=True)
    (root / "configs" / name).write_text(text, encoding="utf-8")
    return Path("configs") / name


def test_load_card_settings_reads_one_block_under_configs(tmp_path: Path) -> None:
    profile = write_profile(tmp_path, EXAMPLE.read_text(encoding="utf-8"))
    assert cards.load_card_settings(tmp_path, profile) == card_settings()
    (tmp_path / "elsewhere.yaml").write_text(EXAMPLE.read_text(encoding="utf-8"), "utf-8")
    with pytest.raises(StoreError):
        cards.load_card_settings(tmp_path, Path("elsewhere.yaml"))


@pytest.mark.parametrize(
    "text",
    [
        "",
        "concept_cards: {}\nextra: 1\n",
        "concept_cards:\n  language_list: [vi]\n  language_list: [en]\n",
        "- concept_cards\n",
        "concept_cards: [unclosed\n",
    ],
)
def test_load_card_settings_refuses_bad_profiles(tmp_path: Path, text: str) -> None:
    with pytest.raises((cards.CardRunError, ValueError)):
        cards.load_card_settings(tmp_path, write_profile(tmp_path, text))


def test_main_reports_a_refusal_with_exit_code_2(tmp_path: Path, capsys: Any) -> None:
    (tmp_path / "elsewhere.yaml").write_text("x: 1\n", encoding="utf-8")
    code = cards.main(
        [
            "plan-escalation",
            "--project-root", str(tmp_path),
            "--real-database", "data",
            "--infor-max-bytes", "4096",
            "--infor-max-description-characters", "1000",
            "--card-profile", "elsewhere.yaml",
            "--card-set", "runs/cards/set1",
            "--base", "runs/base",
            "--accepted-id", "acc",
            "--runtime-profile", "configs/dev.yaml",
            "--plan-id", "p1",
        ]
    )  # fmt: skip
    assert code == 2 and "refused:" in capsys.readouterr().err


ZONE = "Asia/Ho_Chi_Minh"
NOW = dt.datetime(2026, 10, 15, 3, 0, tzinfo=ZoneInfo(ZONE)).timestamp()


def make_ledger(path: Path, rows: list[tuple[str, str, float | None, int | None]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    with connection:
        connection.execute(
            "CREATE TABLE claude_call_reservations (call_id TEXT PRIMARY KEY, role TEXT, "
            "state TEXT, reserved_at REAL, purpose TEXT, job_id TEXT)"
        )
        connection.execute(
            "CREATE TABLE claude_escalation_spend (call_id TEXT PRIMARY KEY, attempts INTEGER)"
        )
        for call_id, state, reserved_at, attempts in rows:
            connection.execute(
                "INSERT INTO claude_call_reservations VALUES (?, 'vlm', ?, ?, 'x', 'j')",
                (call_id, state, reserved_at),
            )
            if attempts is not None:
                connection.execute(
                    "INSERT INTO claude_escalation_spend VALUES (?, ?)", (call_id, attempts)
                )
    connection.close()


def local(hour: int, day: int = 15) -> float:
    return dt.datetime(2026, 10, day, hour, 0, tzinfo=ZoneInfo(ZONE)).timestamp()


LEDGER_ROWS = [
    ("today", "committed", local(1), 2),
    ("yesterday", "committed", local(23, day=14), None),
    ("undated", "reserved", None, None),
    ("cancelled", "cancelled", local(2), None),
    ("pending", "reserved", local(2, day=15), None),
]


def test_calendar_day_calls_refuses_an_unreadable_ledger(tmp_path: Path) -> None:
    ledger = tmp_path / "runs" / "ledger.sqlite3"
    ledger.parent.mkdir(parents=True)
    ledger.write_bytes(b"this is not a sqlite database" * 64)
    with pytest.raises(cards.CardRunError, match="Claude ledger cannot be read"):
        cards.calendar_day_calls(ledger, ZONE, NOW, card_claude().ledger)


def test_calendar_day_calls_counts_from_local_midnight(tmp_path: Path) -> None:
    ledger = tmp_path / "runs" / "ledger.sqlite3"
    settings = card_claude().ledger
    assert cards.calendar_day_calls(ledger, ZONE, NOW, settings) == 0
    make_ledger(ledger, LEDGER_ROWS)
    # today (2 attempts) + undated (over-count) + pending; cancelled and yesterday excluded.
    assert cards.calendar_day_calls(ledger, ZONE, NOW, settings) == 4
    # UTC midnight is 07:00 local the day before, so yesterday's 23:00 call counts there.
    assert cards.calendar_day_calls(ledger, "UTC", NOW, settings) == 5
    before = ledger.read_bytes()
    cards.calendar_day_calls(ledger, ZONE, NOW, settings)
    assert ledger.read_bytes() == before


def test_escalation_order_puts_real_concepts_first_and_is_seeded() -> None:
    categories = {"m1": "generic", "r1": "real", "m2": "vn_cultural", "r2": "real"}
    first = cards._escalation_order(list(categories), categories, 1)
    assert set(first[:2]) == {"r1", "r2"} and set(first[2:]) == {"m1", "m2"}
    assert cards._escalation_order(list(reversed(categories)), categories, 1) == first
    orders = {tuple(cards._escalation_order(list(categories), categories, s)) for s in range(16)}
    assert len(orders) > 1


def card_row(
    settings: ConceptCardSettings, concept_id: str, names: dict[str, list[str]] | None
) -> dict[str, Any]:
    parsed = names is not None
    return {
        "concept_id": concept_id,
        "status": "parsed" if parsed else "failed",
        "failure_reason": None if parsed else FAIL_NO_VALID_RESPONSE,
        "input_sha256": hashlib.sha256(concept_id.encode()).hexdigest(),
        "prompt_revision": settings.prompt_revision,
        "prompt_sha256": settings.prompt_sha256,
        "model_id": "qwen35-2b",
        "model_revision": "f" * 40,
        "images": [
            {
                "file": "1.jpg",
                "source_sha256": "0" * 64,
                "sent_sha256": "0" * 64,
                "media_type": "image/jpeg",
                "width": 56,
                "height": 30,
            }
        ],
        "attempts": [{"seconds": 1.0}],
        "names": names or {},
        "captions": [],
    }


def accept_setup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> ConceptCardSettings:
    settings = card_settings(
        language_list=["vi", "en"],
        folded_copy_languages=[],
        max_captions_per_concept=0,
        neighbour_count=1,
    )
    base = [concept("a", "Phở bò"), concept("b", "Cầu Vàng"), concept("c", "Nón lá", "generic")]
    rows = [
        card_row(settings, "a", {"vi": ["Pho bo"], "en": ["Beef pho", "Golden Bridge", "Hat"]}),
        card_row(settings, "b", {"vi": ["Cầu Vàng"], "en": ["Golden Bridge"]}),
        card_row(settings, "c", None),
    ]
    documents = {"a": "doc a", "b": "doc b", "c": "doc c"}
    table = {
        ("d", "doc a"): [1.0, 0.0, 0.0],
        ("d", "doc b"): [0.0, 1.0, 0.0],
        ("d", "doc c"): [0.6, 0.8, 0.0],
        ("q", "Pho bo"): [1.0, 0.0, 0.0],
        ("q", "Beef pho"): [0.9, 0.1, 0.0],
        ("q", "Hat"): [0.6, 0.8, 0.0],
        ("q", "Cầu Vàng"): [0.0, 1.0, 0.0],
        ("q", "Golden bridge"): [0.0, 1.0, 0.0],
        ("q", "Golden Bridge"): [0.0, 1.0, 0.0],
    }
    directory = tmp_path / "runs" / "cards" / "set1"
    knowledge = SimpleNamespace(
        managed_embedding=None, retrieval=SimpleNamespace(text_projection=None)
    )
    monkeypatch.setattr(cards, "load_card_settings", lambda root, profile: settings)
    monkeypatch.setattr(
        cards,
        "_embedding_inputs",
        lambda arguments, root: (
            knowledge,
            tmp_path / "vectors",
            [],
            documents,
            cards._parsed_contents(rows, settings),
            rows,
        ),
    )
    # A merged set: b's row names its own route, the others take the manifest's.
    rows[1]["route"] = "haiku_escalation"
    manifest = {"sha256": "c" * 64, "route": "local_vlm"}
    monkeypatch.setattr(
        cards, "_load_responses", lambda root, s, card_set: (rows, manifest, directory)
    )
    monkeypatch.setattr(cards, "_base", lambda arguments, root: tuple(base))
    monkeypatch.setattr(vectors, "score_identities", lambda managed, projection: ("q", "d"))
    monkeypatch.setattr(
        vectors, "read_vector", lambda root, identity, text: table[(identity, text)]
    )
    return settings


def arguments(tmp_path: Path, **extra: Any) -> argparse.Namespace:
    return argparse.Namespace(
        project_root=tmp_path,
        card_profile=Path("configs/cards.yaml"),
        card_set=Path("runs/cards/set1"),
        base=Path("runs/base"),
        real_database=Path("data"),
        infor_max_bytes=4096,
        infor_max_description_characters=1000,
        **extra,
    )


def test_accept_applies_collision_then_self_retrieval_and_records_neighbours(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = accept_setup(tmp_path, monkeypatch)
    summary = cards.command_accept(arguments(tmp_path, accepted_id="acc"))
    assert summary["cards"] == 3 and summary["accepted_cards"] == 1
    assert summary["failed"] == {"b": "language_without_name:en", "c": FAIL_NO_VALID_RESPONSE}
    records, manifest = read_bound(tmp_path / "runs/cards/set1/accepted/acc", cards.CARDS_NAME)
    assert manifest["responses_sha256"] == "c" * 64
    assert manifest["self_retrieval_max_rank"] == 1
    by_id = {record["concept_id"]: record for record in records}
    a = by_id["a"]
    assert a["status"] == "accepted"
    assert a["names"] == {"vi": ["Pho bo"], "en": ["Beef pho"]}
    assert a["rejections"] == [
        {"field": "names.en", "value": "Golden Bridge", "reason": REJECT_FOLDED_COLLISION},
        {"field": "names.en", "value": "Hat", "reason": REJECT_SELF_RETRIEVAL},
    ]
    assert a["neighbours"] == ["c"] and by_id["b"]["neighbours"] == ["c"]
    assert [by_id[key]["route"] for key in "abc"] == ["local_vlm", "haiku_escalation", "local_vlm"]
    # A failed card keeps its rejections log but carries no generated text.
    assert by_id["b"]["names"] == {"vi": [], "en": []}
    assert by_id["b"]["rejections"][0]["reason"] == REJECT_FOLDED_COLLISION
    for record in records:
        assert load_card_record(record, settings=settings).as_record() == record
    with pytest.raises(cards.CardRunError, match="written once"):
        cards.command_accept(arguments(tmp_path, accepted_id="acc"))


def test_accept_with_only_self_retrieval_skips_the_collision_rule(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    accept_setup(tmp_path, monkeypatch)
    settings = card_settings(
        language_list=["vi", "en"],
        folded_copy_languages=[],
        max_captions_per_concept=0,
        neighbour_count=0,
        acceptance_rules=["self_retrieval_rank_1"],
    )
    monkeypatch.setattr(cards, "load_card_settings", lambda root, profile: settings)
    cards.command_accept(arguments(tmp_path, accepted_id="acc2"))
    records, _ = read_bound(tmp_path / "runs/cards/set1/accepted/acc2", cards.CARDS_NAME)
    by_id = {record["concept_id"]: record for record in records}
    # Without the collision rule, b keeps "Golden Bridge" (rank 1 for b) and a loses its
    # "Golden Bridge" and "Hat" only to self-retrieval.
    assert by_id["a"]["names"]["en"] == ["Beef pho"]
    assert [item["value"] for item in by_id["a"]["rejections"]] == ["Golden Bridge", "Hat"]
    assert {item["reason"] for item in by_id["a"]["rejections"]} == {REJECT_SELF_RETRIEVAL}
    assert by_id["b"]["status"] == "accepted"
    assert by_id["b"]["names"] == {"vi": ["Cầu Vàng"], "en": ["Golden Bridge"]}
    assert by_id["a"]["neighbours"] == []


@pytest.mark.parametrize(("max_rank", "rejected"), [(2, ["Golden Bridge", "Hat"]), (3, [])])
def test_accept_applies_the_configured_self_retrieval_rank(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, max_rank: int, rejected: list[str]
) -> None:
    accept_setup(tmp_path, monkeypatch)
    settings = card_settings(
        language_list=["vi", "en"],
        folded_copy_languages=[],
        max_captions_per_concept=0,
        neighbour_count=0,
        acceptance_rules=["self_retrieval_rank_1"],
        self_retrieval_max_rank=max_rank,
    )
    monkeypatch.setattr(cards, "load_card_settings", lambda root, profile: settings)
    cards.command_accept(arguments(tmp_path, accepted_id="acc3"))
    records, manifest = read_bound(tmp_path / "runs/cards/set1/accepted/acc3", cards.CARDS_NAME)
    by_id = {record["concept_id"]: record for record in records}
    # "Golden bridge" and "Hat" rank a third (behind b and c): rank 3 keeps them.
    assert [item["value"] for item in by_id["a"]["rejections"]] == rejected
    assert manifest["self_retrieval_max_rank"] == max_rank
    assert manifest["settings_sha256"] == settings.digest()


@pytest.mark.parametrize("route", ["merged", "claude", ""])
def test_accept_refuses_an_unknown_card_route(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, route: str
) -> None:
    accept_setup(tmp_path, monkeypatch)
    _, _, directory = cards._load_responses(tmp_path, card_settings(), Path("x"))
    rows = cards._embedding_inputs(arguments(tmp_path), tmp_path)[5]
    rows[0]["route"] = route
    with pytest.raises(cards.CardRunError, match="unknown card route"):
        cards.command_accept(arguments(tmp_path, accepted_id="acc"))
    assert not (directory / "accepted/acc").exists()


def test_cosine_refuses_a_zero_vector() -> None:
    with pytest.raises(cards.CardRunError):
        cards._cosine([0.0, 0.0], [1.0, 0.0])


@pytest.fixture(scope="module")
def claude_settings() -> Any:
    return load_runtime_settings("configs/dev.yaml", ROOT).settings.claude


def plan_setup(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    claude: Any,
    settings: ConceptCardSettings,
    ledger_rows: list[tuple[str, str, float | None, int | None]],
) -> None:
    base = [concept("r1", "Phở bò"), concept("m1", "Mock one", "generic")]
    base.append(concept("m2", "Mock two", "vn_cultural"))
    rows = [card_row(settings, item.concept_id, None) for item in base]
    accepted = [
        {"concept_id": row["concept_id"], "status": "failed", "failure_reason": "x"} for row in rows
    ]
    directory = tmp_path / "runs" / "cards" / "set1"
    ledger_path = "runs/claude/ledger.sqlite3"
    if ledger_rows:
        make_ledger(tmp_path / ledger_path, ledger_rows)
    patched = claude.model_copy(
        update={"ledger": claude.ledger.model_copy(update={"path": ledger_path})}
    )
    runtime = SimpleNamespace(settings=SimpleNamespace(claude=patched))
    monkeypatch.setattr(cards, "load_card_settings", lambda root, profile: settings)
    monkeypatch.setattr(
        cards, "_load_responses", lambda root, s, card_set: (rows, {"sha256": "c" * 64}, directory)
    )
    monkeypatch.setattr(cards, "read_bound", lambda path, name: (accepted, {"sha256": "d" * 64}))
    monkeypatch.setattr(cards, "_base", lambda arguments, root: tuple(base))
    monkeypatch.setattr("image_correction.config.load_runtime_settings", lambda p, r: runtime)
    monkeypatch.setattr(
        cards, "time", SimpleNamespace(time=lambda: NOW, perf_counter=time.perf_counter)
    )


def plan_arguments(tmp_path: Path, plan_id: str = "p1") -> argparse.Namespace:
    return arguments(
        tmp_path,
        accepted_id="acc",
        plan_id=plan_id,
        runtime_profile=Path("configs/dev.yaml"),
    )


def read_plan(tmp_path: Path, plan_id: str = "p1") -> dict[str, Any]:
    path = tmp_path / "runs/cards/set1/accepted/acc/plans" / plan_id / cards.PLAN_NAME
    return dict(json.loads(path.read_text(encoding="utf-8")))


def test_plan_caps_by_run_and_lists_the_rest_as_deferred(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, claude_settings: Any
) -> None:
    settings = card_settings(
        calendar_day_zone=ZONE, max_cloud_calls_per_run=2, max_cloud_calls_per_calendar_day=40
    )
    plan_setup(tmp_path, monkeypatch, claude_settings, settings, [])
    summary = cards.command_plan_escalation(plan_arguments(tmp_path))
    plan = read_plan(tmp_path)
    assert summary["status"] == plan["status"] == "paid run pending user permission"
    assert plan["planned_calls"] == 2 and plan["failed_local_cards"] == 3
    assert plan["calls"][0]["concept_id"] == "r1"
    assert len(plan["deferred"]) == 1
    assert plan["deferred"][0]["reason"] == "cloud_budget_exhausted"
    assert plan["calls_today_before_run"] == 0
    assert plan["model_id"] == claude_settings.escalation.model_id
    call = plan["calls"][0]
    user_text = card_user_text(
        keyword="Phở bò", description="About Phở bò.", settings=settings, image_count=1
    )
    schema = json.dumps(card_response_schema(settings, 1), separators=(",", ":"))
    text_upper = (
        len(settings.prompt_text.encode())
        + len(user_text.encode())
        + len(b"IMAGE_LABEL: image_1")
        + len(schema)
    )
    # 56 x 30 pixels are 2 x 2 patches of 28 pixels.
    assert call["input_tokens_upper"] == text_upper + 4
    assert call["max_output_tokens"] == claude_settings.max_output_tokens
    assert float(plan["worst_case_usd_total"]) > 0
    assert "monthly_credit_usd" in plan
    with pytest.raises(cards.CardRunError, match="written once"):
        cards.command_plan_escalation(plan_arguments(tmp_path))


def test_plan_counts_todays_ledger_calls_against_the_day_cap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, claude_settings: Any
) -> None:
    settings = card_settings(
        calendar_day_zone=ZONE, max_cloud_calls_per_run=5, max_cloud_calls_per_calendar_day=5
    )
    plan_setup(tmp_path, monkeypatch, claude_settings, settings, LEDGER_ROWS)
    cards.command_plan_escalation(plan_arguments(tmp_path))
    plan = read_plan(tmp_path)
    room = (5 - 4) // claude_settings.attempts_per_call
    assert plan["calls_today_before_run"] == 4
    assert plan["planned_calls"] == min(3, room)
    assert len(plan["deferred"]) == 3 - plan["planned_calls"]


def test_plan_plans_nothing_when_the_day_is_spent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, claude_settings: Any
) -> None:
    settings = card_settings(
        calendar_day_zone=ZONE, max_cloud_calls_per_run=3, max_cloud_calls_per_calendar_day=3
    )
    plan_setup(tmp_path, monkeypatch, claude_settings, settings, LEDGER_ROWS)
    cards.command_plan_escalation(plan_arguments(tmp_path))
    plan = read_plan(tmp_path)
    assert plan["planned_calls"] == 0 and len(plan["deferred"]) == 3
    assert plan["worst_case_usd_total"] == "0.000000"


def test_plan_never_plans_a_card_that_already_has_a_haiku_row(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, claude_settings: Any
) -> None:
    settings = card_settings(
        calendar_day_zone=ZONE, max_cloud_calls_per_run=5, max_cloud_calls_per_calendar_day=40
    )
    plan_setup(tmp_path, monkeypatch, claude_settings, settings, [])
    rows = cards._load_responses(tmp_path, settings, Path("x"))[0]
    rows[1]["route"] = "haiku_escalation"
    rows[2]["route"] = "local_vlm"
    cards.command_plan_escalation(plan_arguments(tmp_path))
    plan = read_plan(tmp_path)
    assert sorted(call["concept_id"] for call in plan["calls"]) == ["m2", "r1"]
    assert plan["deferred"] == [{"concept_id": "m1", "reason": "already_escalated"}]
    assert plan["failed_local_cards"] == 2


@pytest.mark.parametrize(
    "changes",
    [
        {"cloud_route": "none", "max_cloud_calls_per_run": 0},
        {"rights_class_uses": {"rnd_noncommercial": ["local_vlm"]}},
    ],
)
def test_plan_refuses_a_profile_without_a_permitted_cloud_route(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, claude_settings: Any, changes: dict[str, Any]
) -> None:
    settings = card_settings(**changes)
    plan_setup(tmp_path, monkeypatch, claude_settings, settings, [])
    with pytest.raises(cards.CardRunError):
        cards.command_plan_escalation(plan_arguments(tmp_path))
    assert not (tmp_path / "runs/cards/set1/accepted/acc/plans").exists()


def card_claude() -> ClaudeSettings:
    """The test Claude profile with only the concept_card escalation on (per-request trigger)."""

    raw = claude_fixtures.profile()
    for switch in raw["roles"].values():
        switch["enabled"] = False
    block = raw["escalation"]
    block["enabled"] = True
    for name, switch in block["roles"].items():
        switch["enabled"] = name == "concept_card"
    block["triggers"]["per_request"]["enabled"] = True
    block["triggers"]["failure_rate_window"]["enabled"] = False
    return ClaudeSettings.model_validate(raw)


def card_message(settings: ConceptCardSettings, *, stop: str = "end_turn") -> Any:
    return claude_fixtures.message(valid_answer(settings, 1), stop=stop)


class ScriptedMessages(claude_fixtures.FakeClient):
    """Labelled Claude Messages double: replies or raises in order, never opens HTTP."""

    def __init__(self, steps: list[Any]) -> None:
        super().__init__()
        self.steps = list(steps)

    async def create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        step = self.steps.pop(0)
        if isinstance(step, BaseException):
            raise step
        return step


class EscalationRun:
    """Labelled setup of one paid-run plan: the real ClaudeStageClient and ledger under
    tmp_path with a scripted Messages double (claude_fixtures) in place of the HTTP client."""

    def __init__(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        steps: list[Any],
        settings: ConceptCardSettings | None = None,
        claude: ClaudeSettings | None = None,
        images: dict[str, bytes] | None = None,
    ) -> None:
        self.root = tmp_path
        self.settings = settings or card_settings(max_captions_per_concept=1)
        self.claude = claude or card_claude()
        base = [concept("r1", "Phở bò"), concept("m1", "Mock one", "generic")]
        base.append(concept("m2", "Mock two", "vn_cultural"))
        self.rows: list[dict[str, Any]] = []
        calls = []
        for item in base:
            folder = tmp_path / "data" / item.concept_id
            folder.mkdir(parents=True)
            data = (images or {}).get(item.concept_id) or image_bytes((56, 30), "JPEG")
            (folder / "1.jpg").write_bytes(data)
            sha = hashlib.sha256((folder / "1.jpg").read_bytes()).hexdigest()
            row = card_row(self.settings, item.concept_id, None)
            row["input_sha256"] = card_input_sha256(
                concept_id=item.concept_id,
                keyword=item.keyword,
                description=item.description,
                image_sha256=[sha],
                settings=self.settings,
            )
            self.rows.append(row)
            if item.concept_id != "m2":
                calls.append(
                    {
                        "concept_id": item.concept_id,
                        "input_sha256": row["input_sha256"],
                        "images": [{"file": "1.jpg", "source_sha256": sha}],
                    }
                )
        self.plan: dict[str, Any] = {
            "status": cards.PLAN_STATUS,
            "claude_call_role": "concept_card",
            "settings_sha256": self.settings.digest(),
            "accepted_sha256": "d" * 64,
            "prompt_sha256": self.settings.prompt_sha256,
            "model_id": self.claude.escalation.model_id,
            "attempts_per_call": self.claude.attempts_per_call,
            "calls": calls,
        }
        directory = tmp_path / "runs" / "cards" / "set1"
        self.plan_path = directory / "accepted/acc/plans/p1" / cards.PLAN_NAME
        self.write_plan()
        self.fake = ScriptedMessages(steps)
        project_paths = claude_fixtures.paths(tmp_path)
        runtime = SimpleNamespace(
            settings=SimpleNamespace(claude=self.claude), project_paths=project_paths
        )

        def stage_client(resolved: Any, *, ledger: Any) -> ClaudeStageClient:
            return ClaudeStageClient(
                project_paths,
                self.claude,
                ledger,
                claude_fixtures.DummySecretLoader(),  # type: ignore[arg-type]
                allow_cloud=True,
                client_factory=claude_fixtures.FakeFactory(self.fake),
            )

        manifest = {"sha256": "c" * 64, "route": "local_vlm"}
        monkeypatch.setattr(cards, "load_card_settings", lambda root, profile: self.settings)
        monkeypatch.setattr(
            cards, "_load_responses", lambda root, s, card_set: (self.rows, manifest, directory)
        )
        monkeypatch.setattr(cards, "read_bound", lambda path, name: ([], {"sha256": "d" * 64}))
        monkeypatch.setattr(cards, "_base", lambda arguments, root: tuple(base))
        monkeypatch.setattr("image_correction.config.load_runtime_settings", lambda p, r: runtime)
        monkeypatch.setattr(
            "image_correction.claude_runtime.claude_stage_client_from_settings", stage_client
        )

    def write_plan(self) -> None:
        self.plan_path.parent.mkdir(parents=True, exist_ok=True)
        self.plan_path.write_text(json.dumps(self.plan), encoding="utf-8")

    def arguments(self) -> argparse.Namespace:
        return arguments(
            self.root,
            accepted_id="acc",
            plan_id="p1",
            runtime_profile=Path("configs/dev.yaml"),
            merged_set_id="merged1",
            user_permission="decision-372",
        )

    def merged(self) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        return read_bound(
            self.root / self.settings.card_store_path / "merged1", cards.RESPONSES_NAME
        )


def strings(value: Any) -> list[str]:
    """Every string leaf of a request fragment."""

    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [text for item in value.values() for text in strings(item)]
    if isinstance(value, (list, tuple)):
        return [text for item in value for text in strings(item)]
    return []


def test_run_escalation_settles_each_planned_card_and_merges_the_rest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = card_settings(max_captions_per_concept=1)
    steps = [card_message(settings), card_message(settings, stop="refusal")]
    run = EscalationRun(tmp_path, monkeypatch, steps, settings=settings)
    with pytest.raises(cards.CardRunError) as error:
        cards.command_run_escalation(run.arguments())
    assert isinstance(error.value.__cause__, cards.CardRunError)
    assert str(error.value.__cause__) == "settled_cost_missing"
    records, manifest = run.merged()
    assert [record["concept_id"] for record in records] == ["r1", "m1", "m2"]
    r1, m1, m2 = records
    assert r1["route"] == m1["route"] == "haiku_escalation" and m2["route"] == "local_vlm"
    assert r1["status"] == "parsed" and r1["names"]["vi"] == ["name vi"]
    assert r1["model_id"] == run.claude.model_id
    assert r1["model_revision"] == f"capability-snapshot:{run.claude.capability_snapshot_sha256}"
    (attempt,) = r1["attempts"]
    assert attempt["call_id"] == "concept-card.merged1.r1"
    assert attempt["usage"] == {
        "input_tokens": 12,
        "output_tokens": 4,
        "cache_creation_input_tokens": 0,
        "cache_read_input_tokens": 0,
    }
    assert attempt["message_id"] == "msg_test" and attempt["stop_reason"] == "end_turn"
    assert m1["status"] == "failed" and m1["failure_reason"] == FAIL_NO_VALID_RESPONSE
    assert m1["names"] == {} and "settled_usd" not in m1["attempts"][0]
    assert m2 == run.rows[2] | {"route": "local_vlm"}
    assert manifest["route"] == "merged" and manifest["aborted"] == "CardRunError"
    assert manifest["planned_calls"] == 2 and manifest["settled_calls"] == 1
    assert manifest["settled_usd"] is None
    assert manifest["user_permission"] == "decision-372"
    assert manifest["plan_sha256"] == hashlib.sha256(run.plan_path.read_bytes()).hexdigest()
    assert manifest["claude_call_role"] == "concept_card"
    # The sent request: the card prompt and one labelled reference image.
    first = run.fake.calls[0]
    assert first["model"] == run.claude.model_id
    assert settings.prompt_text in strings(first["system"])
    assert any("REFERENCE:image_1" in text for text in strings(first["messages"]))
    # Both calls are in the ledger, so the calendar-day count of the next plan sees them.
    ledger = tmp_path / run.claude.ledger.path
    zone = settings.calendar_day_zone
    assert cards.calendar_day_calls(ledger, zone, time.time(), run.claude.ledger) == 2
    with pytest.raises(cards.CardRunError, match="written once"):
        cards.command_run_escalation(run.arguments())


@pytest.mark.parametrize(
    "change",
    [
        {"status": "draft"},
        {"claude_call_role": "audit"},
        {"settings_sha256": "0" * 64},
        {"accepted_sha256": "0" * 64},
        {"prompt_sha256": "0" * 64},
        {"model_id": "claude-other"},
        {"attempts_per_call": 2},
    ],
)
def test_run_escalation_refuses_a_plan_that_does_not_match(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, change: dict[str, Any]
) -> None:
    run = EscalationRun(tmp_path, monkeypatch, [])
    run.plan |= change
    run.write_plan()
    with pytest.raises(cards.CardRunError, match="does not match"):
        cards.command_run_escalation(run.arguments())
    assert run.fake.calls == []
    assert not (tmp_path / run.settings.card_store_path / "merged1").exists()


def test_run_escalation_refuses_a_plan_over_the_run_cap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = card_settings(max_captions_per_concept=1, max_cloud_calls_per_run=1)
    run = EscalationRun(tmp_path, monkeypatch, [], settings=settings)
    with pytest.raises(cards.CardRunError, match="max_cloud_calls_per_run"):
        cards.command_run_escalation(run.arguments())
    assert run.fake.calls == []


def test_run_escalation_counts_todays_ledger_calls_against_the_day_cap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = card_settings(
        max_captions_per_concept=1, max_cloud_calls_per_run=3, max_cloud_calls_per_calendar_day=3
    )
    run = EscalationRun(tmp_path, monkeypatch, [], settings=settings)
    make_ledger(tmp_path / run.claude.ledger.path, [("earlier", "committed", time.time(), 2)])
    with pytest.raises(cards.CardRunError, match="2 calls today plus 2"):
        cards.command_run_escalation(run.arguments())
    assert run.fake.calls == []


def test_run_escalation_refuses_twice_named_or_unknown_concepts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = EscalationRun(tmp_path, monkeypatch, [])
    first = run.plan["calls"][0]
    for calls in ([first, first], [first | {"concept_id": "zz"}]):
        run.plan["calls"] = calls
        run.write_plan()
        with pytest.raises(cards.CardRunError, match="twice or outside"):
            cards.command_run_escalation(run.arguments())
    assert run.fake.calls == []


def test_run_escalation_needs_the_concept_card_role_enabled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    raw = card_claude().model_dump(mode="json")
    raw["escalation"]["roles"]["concept_card"]["enabled"] = False
    raw["escalation"]["roles"]["verification"]["enabled"] = True
    run = EscalationRun(tmp_path, monkeypatch, [], claude=ClaudeSettings.model_validate(raw))
    with pytest.raises(cards.CardRunError, match="concept_card"):
        cards.command_run_escalation(run.arguments())


def test_run_escalation_checks_every_planned_image_before_the_first_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = card_settings(max_captions_per_concept=1)
    run = EscalationRun(tmp_path, monkeypatch, [card_message(settings)], settings=settings)
    # The second planned card's image changed: nothing is sent, not even the first card.
    (tmp_path / "data/m1/1.jpg").write_bytes(image_bytes((56, 31), "JPEG"))
    with pytest.raises(cards.CardRunError, match="0 of 2 calls") as caught:
        cards.command_run_escalation(run.arguments())
    assert "image changed since the plan" in str(caught.value.__cause__)
    assert run.fake.calls == []
    assert run.merged()[1]["settled_calls"] == 0


def test_run_escalation_keeps_settled_calls_when_a_later_call_aborts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = card_settings(max_captions_per_concept=1)
    run = EscalationRun(tmp_path, monkeypatch, [card_message(settings)], settings=settings)
    complete = ClaudeStageClient.complete
    seen: list[str] = []

    async def abort_second(self: ClaudeStageClient, request: Any, *args: Any, **kw: Any) -> Any:
        seen.append(request.call_id)
        if len(seen) == 2:
            raise RuntimeError("transport lost")
        return await complete(self, request, *args, **kw)

    monkeypatch.setattr(ClaudeStageClient, "complete", abort_second)
    with pytest.raises(cards.CardRunError, match="1 of 2 calls"):
        cards.command_run_escalation(run.arguments())
    records, manifest = run.merged()
    assert manifest["aborted"] == "RuntimeError" and manifest["settled_calls"] == 1
    assert [record["route"] for record in records] == ["haiku_escalation", "local_vlm", "local_vlm"]
    assert records[0]["status"] == "parsed" and len(run.fake.calls) == 1


def noise_jpeg(size: tuple[int, int]) -> bytes:
    """A JPEG whose lossless PNG transfer copy is large (seeded noise, deterministic)."""

    buffer = io.BytesIO()
    noise = random.Random(7).randbytes(size[0] * size[1] * 3)
    Image.frombytes("RGB", size, noise).save(buffer, format="JPEG", quality=95)
    return buffer.getvalue()


def test_run_escalation_writes_a_card_the_client_refuses_without_a_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = card_settings(max_captions_per_concept=1)
    raw = card_claude().model_dump(mode="json")
    raw["max_total_image_bytes"] = 20_000
    claude = ClaudeSettings.model_validate(raw)
    # r1 (planned first) carries an image over the transfer budget; m1 fits.
    big = {"r1": noise_jpeg((300, 300))}
    run = EscalationRun(
        tmp_path, monkeypatch, [card_message(settings)], settings, claude, images=big
    )
    summary = cards.command_run_escalation(run.arguments())
    assert summary["calls"] == 1 and summary["refused_before_call"] == ["r1"]
    assert summary["failed"] == {"r1": cards.CLIENT_REFUSED_ERROR}
    records, manifest = run.merged()
    r1, m1, _ = records
    assert r1["route"] == "haiku_escalation" and r1["status"] == "failed"
    (attempt,) = r1["attempts"]
    assert attempt["error"] == cards.CLIENT_REFUSED_ERROR
    # r1 fits its own per-image bound; the 20 kB total is the cause, and the detail says so.
    assert "exceed the total transfer bound" in attempt["detail"] and "usage" not in attempt
    assert m1["status"] == "parsed"
    assert manifest["settled_calls"] == 1 and manifest["refused_before_call"] == ["r1"]
    # Only m1 was sent and reserved.
    assert len(run.fake.calls) == 1
    ledger = tmp_path / run.claude.ledger.path
    zone = settings.calendar_day_zone
    assert cards.calendar_day_calls(ledger, zone, time.time(), run.claude.ledger) == 1


def test_run_escalation_refuses_a_card_input_that_changed_since_the_plan(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = EscalationRun(tmp_path, monkeypatch, [])
    run.rows[0]["input_sha256"] = "0" * 64
    with pytest.raises(cards.CardRunError, match="0 of 2 calls"):
        cards.command_run_escalation(run.arguments())
    assert run.fake.calls == []
    assert run.merged()[1]["aborted"] == "CardRunError"
