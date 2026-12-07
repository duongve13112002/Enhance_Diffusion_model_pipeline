"""CPU tests of the R3-PHASE-A0 measurement scripts (tiny synthetic fixtures, no models).

The scripts live outside ``src`` and import their stdlib helper as ``common``; it is loaded
first under that name so every script binds the same module.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import sqlite3
import sys
from pathlib import Path
from types import ModuleType

import pytest
from claude_fixtures import settings as claude_settings
from hypothesis import given
from hypothesis import strategies as st
from PIL import Image

from tests.unit.test_planner_attempt_detail import PROMPT, run_service
from tests.unit.test_requirement_planner import valid_payload

_SCRIPTS = Path(__file__).resolve().parents[2] / "scripts" / "r3_a0"
_MAP = Path(__file__).resolve().parents[2] / "evaluation-data" / "r3-a0" / "kb-keyword-map-v1.json"


def _load(name: str, module_name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(module_name, _SCRIPTS / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


common = _load("common", "common")
judge = _load("vlm_judge_reader", "r3_a0_vlm_judge_reader")
planner = _load("planner_only", "r3_a0_planner_only")
kb = _load("kb_embedding_compare", "r3_a0_kb_embedding_compare")
label = _load("label_page", "r3_a0_label_page")
score = _load("score_ocr", "r3_a0_score_ocr")
edit = _load("edit_capacity", "r3_a0_edit_capacity")
readers = _load("ocr_readers", "r3_a0_ocr_readers")
agreement = _load("agreement", "r3_a0_agreement")
review = _load("ocr_review", "r3_a0_ocr_review")
confirm = _load("text_confirm_page", "r3_a0_text_confirm_page")
boxes = _load("ocr_boxes", "r3_a0_ocr_boxes")
positions = _load("ocr_positions", "r3_a0_ocr_positions")
v3mod = _load("ocr_v3", "r3_a0_ocr_v3")
grounding = _load("vlm_grounding", "r3_a0_vlm_grounding")

NOTE = """I. Ignored
1. not a case
II. Generation
1. A man eats pho
2, Vịnh Hạ Long
III. Edit
a) source a
1. Đổi áo
b) source b
1. Cậu bé đội mũ
"""
EXTRA = """IV. Extra generation
1. Golden Bridge at sunrise (tests landmark)
V. Extra edit
c) source c
1. Thêm một cậu bạn (count)
d) no source
1. Source: case II.1 output. Prompt: A man eats pho bo (repeat)
"""


def test_prompt_set_sections_sources_and_grader_notes() -> None:
    cases = common.parse_prompt_set(NOTE, EXTRA)
    assert [case.case_id for case in cases] == [
        "II.1",
        "II.2",
        "III.a.1",
        "III.b.1",
        "IV.1",
        "V.c.1",
        "V.d.1",
    ]
    by_id = {case.case_id: case for case in cases}
    assert by_id["II.2"].text == "Vịnh Hạ Long"
    assert by_id["III.b.1"].source_image == common.EDIT_SOURCES["b"]
    assert by_id["IV.1"].text == "Golden Bridge at sunrise"
    assert by_id["V.c.1"].text == "Thêm một cậu bạn"
    assert by_id["V.d.1"].text == "A man eats pho bo"
    assert by_id["V.d.1"].source_image is None
    flows = {case.case_id.split(".")[0]: set() for case in cases}
    for case in cases:
        flows[case.case_id.split(".")[0]].add(case.flow)
    assert flows == {"II": {"generation"}, "III": {"edit"}, "IV": {"generation"}, "V": {"edit"}}


@pytest.mark.parametrize(
    ("note", "extra", "message"),
    [
        ("III. Edit\n1. orphan\n", "", "outside a subsection"),
        ("II. Gen\n1. a\n1. b\n", "", "duplicate"),
        ("", "V. Extra\nd) x\n1. no prompt field\n", "Prompt:"),
        ("III. Edit\nd) x\n", "V. Extra\nz) bad\n", None),
    ],
)
def test_prompt_set_refuses_malformed_layout(note: str, extra: str, message: str | None) -> None:
    if message is None:
        assert common.parse_prompt_set(note, extra) == []  # 'z)' is not a subsection marker
        return
    with pytest.raises(common.PromptSetError, match=message):
        common.parse_prompt_set(note, extra)


def test_normalisers_and_line_found() -> None:
    assert common.normalize_lenient("Phở Bò, Đà Nẵng!") == "phobodanang"
    assert common.normalize_strict("  Phở\n  Bò ") == "Phở Bò"
    assert common.line_found("PHO BO", "xx phở bò yy", "lenient")
    assert not common.line_found("PHO BO", "xx phở bò yy", "strict")
    assert common.line_found("Phở Bò", "a Phở  Bò b", "strict")
    assert not common.line_found("...", "anything", "lenient")  # empty needle never matches
    with pytest.raises(ValueError, match="unknown text mode"):
        common.line_found("a", "a", "fuzzy")


_TEXT = st.text(alphabet=st.characters(codec="utf-8", exclude_categories=("Cs",)), max_size=20)


@given(prefix=_TEXT, needle=_TEXT, suffix=_TEXT)
def test_lenient_match_survives_any_surrounding_text(prefix: str, needle: str, suffix: str) -> None:
    normalised = common.normalize_lenient(needle)
    assert common.line_found(needle, prefix + needle + suffix, "lenient") == bool(normalised)


def test_levenshtein() -> None:
    assert common.levenshtein("kitten", "sitting") == 3
    assert common.levenshtein("", "abc") == 3


def _gt() -> dict:
    return {
        "images": [
            {
                "image_id": "one",
                "lines": [
                    {"text": "Phở Bò", "lenient": "certain", "strict": "certain"},
                    {"text": "Gia Truyền", "lenient": "certain", "strict": "uncertain"},
                    {"text": "??", "lenient": "uncertain", "strict": "uncertain"},
                ],
            },
            {
                "image_id": "two",
                "lines": [{"text": "LANDMARK", "lenient": "certain", "strict": "certain"}],
            },
            {
                "image_id": "three",
                "lines": [{"text": "x", "lenient": "uncertain", "strict": "uncertain"}],
            },
        ]
    }


def test_score_reader_counts_only_certain_lines_and_missing_output() -> None:
    outputs = {"one": "PHO BO\ngia truyen"}
    lenient = common.score_reader(_gt(), outputs, "lenient")
    assert (lenient["found"], lenient["scored_lines"]) == (2, 3)
    assert [image["image_id"] for image in lenient["images"]] == ["one", "two"]
    assert lenient["images"][1] == {
        "image_id": "two",
        "scored_lines": 1,
        "found": 0,
        "missed": ["LANDMARK"],
        "matches": [],
        "output_present": False,
        "status": "missing",
    }
    assert lenient["images"][0]["matches"] == [
        {"ground_truth": "Phở Bò", "reader": "PHO BO", "similarity": 1.0},
        {"ground_truth": "Gia Truyền", "reader": "gia truyen", "similarity": 1.0},
    ]
    strict = common.score_reader(_gt(), outputs, "strict")
    assert (strict["found"], strict["scored_lines"]) == (0, 2)
    assert common.score_reader({"images": []}, {}, "strict")["line_recall"] is None


def _repeated_gt(*texts: str) -> dict:
    lines = [{"text": text, "lenient": "certain", "strict": "certain"} for text in texts]
    return {"images": [{"image_id": "wm", "lines": lines}]}


def test_score_reader_one_reading_credits_one_repeated_copy() -> None:
    gt = _repeated_gt(*["GATEXCO 20"] * 7)
    for mode in ("lenient", "strict"):
        scored = common.score_reader(gt, {"wm": "GATEXCO 20"}, mode)
        assert (scored["found"], scored["scored_lines"]) == (1, 7)
        assert scored["images"][0]["missed"] == ["GATEXCO 20"] * 6
    # one reader line holding two different ground-truth lines also credits only one
    merged = common.score_reader(_repeated_gt("WM", "COMM"), {"wm": "WM COMM"}, "lenient")
    assert merged["found"] == 1


def test_score_reader_two_readings_match_two_copies() -> None:
    gt = _repeated_gt("GATEXCO 20", "GATEXCO 20", "CO 20")
    scored = common.score_reader(gt, {"wm": "GATEXCO 20<br>gatexco 20"}, "lenient")
    assert scored["found"] == 2 and scored["images"][0]["missed"] == ["CO 20"]
    # exact copies win their own line first; the shorter CO 20 then takes a leftover line
    scored = common.score_reader(gt, {"wm": "CO 20\nGATEXCO 20\nGATEXCO 20"}, "strict")
    assert scored["found"] == 3
    assert [m["reader"] for m in scored["images"][0]["matches"]] == [
        "GATEXCO 20",
        "GATEXCO 20",
        "CO 20",
    ]


def test_repeated_pattern_counts_once_per_distinct_text_and_loops_are_reported() -> None:
    def line(text: str, repeated: bool) -> dict:
        row = {"text": text, "lenient": "certain", "strict": "certain"}
        return {**row, "repeated_pattern": True} if repeated else row

    lines = [line("GATEXCO 20", False), line("Gatexco 20", True), line("GATEXCO 20", True)]
    lines += [line("CO 20", True), line("CO 20", True), line("Phở", False), line("Phở", False)]
    gt = {"images": [{"image_id": "wm", "lines": lines}]}
    loop = "\n".join(["GATEXCO 20"] * 63)
    lenient = common.score_reader(gt, {"wm": loop}, "lenient")
    # GATEXCO 20 (the unflagged line absorbs its copies), CO 20, and both unflagged Phở lines
    assert (lenient["found"], lenient["scored_lines"]) == (2, 4)
    assert lenient["images"][0]["missed"] == ["Phở", "Phở"]
    # strict keeps "Gatexco 20" apart from "GATEXCO 20": one more distinct text
    assert common.score_reader(gt, {"wm": loop}, "strict")["scored_lines"] == 5
    assert common.repeated_reader_lines(loop + "\nA\nB\nB") == [
        {"text": "GATEXCO 20", "count": 63},
        {"text": "B", "count": 2},
    ]


def test_match_lines_spans_split_lines_minimally_and_never_reuses_one() -> None:
    assert common.match_lines(["Phở Bò"], ["x", "Phở", "Bò", "y"], "strict") == [(0, 1, 3, 1.0)]
    # greedy by similarity: the exact line goes to the exact ground truth, not the superstring
    assert common.match_lines(["CO 20", "GATEXCO 20"], ["GATEXCO 20"], "lenient") == [
        (1, 0, 1, 1.0)
    ]
    assert common.match_lines(["A", "B"], [], "lenient") == []
    with pytest.raises(ValueError, match="unknown text mode"):
        common.match_lines(["a"], ["a"], "fuzzy")


def test_parse_gold_and_rank_metrics() -> None:
    assert common.parse_gold("none") == ()
    assert common.parse_gold("a, b|c") == (("a",), ("b", "c"))
    with pytest.raises(ValueError, match="empty gold group"):
        common.parse_gold("a,,b")
    ranked = [("x", 0.9), ("b", 0.8), ("a", 0.5), ("c", 0.4)]
    metrics = common.rank_metrics(ranked, (("a",), ("b", "c")), ["x"], [1, 2])
    assert metrics["recall_at"] == {"1": 0.0, "2": 0.5}
    assert metrics["reciprocal_rank"] == 0.5
    assert metrics["margin"] == pytest.approx(0.8 - 0.9)
    assert metrics["forbid_hits"] == ["x"]
    none_metrics = common.rank_metrics(ranked, (), ["c"], [2])
    assert "recall_at" not in none_metrics and none_metrics["forbid_hits"] == []
    assert none_metrics["top_score"] == 0.9


_NAME = st.text(alphabet="abcdefghijklmnopqrstuvwxyz_0123456789", min_size=1, max_size=8)


@given(st.lists(st.lists(_NAME, min_size=1, max_size=3), min_size=1, max_size=4))
def test_parse_gold_round_trips(groups: list[list[str]]) -> None:
    spec = ", ".join("|".join(group) for group in groups)
    assert common.parse_gold(spec) == tuple(tuple(group) for group in groups)


def test_require_inside(tmp_path: Path) -> None:
    root = tmp_path / "root"
    (root / "a").mkdir(parents=True)
    assert common.require_inside(root, root / "a" / ".." / "a") == (root / "a").resolve()
    with pytest.raises(ValueError, match="outside the project root"):
        common.require_inside(root, root / ".." / "elsewhere")


@given(st.integers(1, 5000), st.integers(1, 5000), st.integers(1, 3000))
def test_target_size_never_enlarges(width: int, height: int, limit: int) -> None:
    new_width, new_height = common.target_size(width, height, limit)
    assert 1 <= new_width <= width and 1 <= new_height <= height
    if max(width, height) <= limit:
        assert (new_width, new_height) == (width, height)
    else:
        assert max(new_width, new_height) <= limit


def test_target_size_refuses_non_positive() -> None:
    with pytest.raises(ValueError):
        common.target_size(0, 10, 10)
    assert common.target_size(3000, 1500, 1536) == (1536, 768)


def test_gpu_sample_parsing_and_unavailable_summary() -> None:
    assert common.parse_gpu_sample("6110, 71, 99") == {
        "memory_used_mib": 6110.0,
        "temperature_c": 71.0,
        "utilization_pct": 99.0,
    }
    assert common.parse_gpu_sample("[N/A], 40, 0") is None
    assert common.parse_gpu_sample("1, 2") is None
    sampler = common.GpuSampler(1.0)
    sampler._executable = None
    assert sampler.sample_once() is None
    assert sampler.summary() == {"status": "unavailable", "reason": "nvidia-smi not found"}
    with pytest.raises(ValueError):
        common.GpuSampler(0)


@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        ("Pass.", "pass"),
        ("**FAIL** because", "fail"),
        ("unsure", "unsure"),
        ("Yes", "unparsed"),
        ("", "unparsed"),
        (None, "unparsed"),
        ("   ", "unparsed"),
        ("passed", "unparsed"),
    ],
)
def test_parse_answer(reply: str | None, expected: str) -> None:
    assert judge.parse_answer(reply) == expected


def test_image_data_uri_uses_decoded_format(tmp_path: Path) -> None:
    webp = tmp_path / "a.webp"
    Image.new("RGB", (4, 4)).save(webp, format="WEBP")
    misnamed = tmp_path / "b.png"
    Image.new("RGB", (4, 4)).save(misnamed, format="JPEG")
    assert judge.image_data_uri(misnamed).startswith("data:image/jpeg;base64,")
    with pytest.raises(ValueError, match="unsupported image type"):
        judge.image_data_uri(webp)


def test_reader_data_uri_converts_webp_losslessly(tmp_path: Path) -> None:
    import base64
    import io

    webp = tmp_path / "a.webp"
    pixels = Image.new("RGB", (6, 4))
    pixels.putpixel((1, 2), (200, 10, 30))
    pixels.save(webp, format="WEBP", lossless=True)
    uri, size = judge.reader_data_uri(webp, 1536)
    assert size == [6, 4] and uri.startswith("data:image/png;base64,")
    decoded = Image.open(io.BytesIO(base64.b64decode(uri.split(",", 1)[1])))
    with Image.open(webp) as original:
        assert decoded.convert("RGB").tobytes() == original.convert("RGB").tobytes()
    jpeg = tmp_path / "b.jpg"
    Image.new("RGB", (6, 4)).save(jpeg, format="JPEG")
    assert judge.reader_data_uri(jpeg, 1536) == (judge.image_data_uri(jpeg), [6, 4])
    uri, size = judge.reader_data_uri(jpeg, 3)
    assert size == [3, 2] and uri.startswith("data:image/png;base64,")


def _rubric() -> dict:
    return {
        "judge_protocol": {
            "question_template": "Q: {requirement}?",
            "quality_template": "Quality?",
        },
        "cases": {"c1": {"prompt": "A <b>cat</b>", "requirements": ["a cat", "the cat is black"]}},
        "images": [
            {"image_id": "img-1", "case": "c1", "path": "runs/x/one.png"},
            {"image_id": "img-2", "case": "c1", "path": "runs/x/two.png"},
        ],
    }


def test_judge_questions_one_call_per_requirement_plus_quality() -> None:
    items = judge.judge_questions(_rubric())
    assert len(items) == 6
    assert [item["question_id"] for item in items[:3]] == ["r1", "r2", "quality"]
    assert items[1]["prompt"] == "Q: the cat is black?"
    assert items[2]["prompt"] == "Quality?"


def test_planner_case_selection_and_ledger(tmp_path: Path) -> None:
    cases = common.parse_prompt_set(NOTE, EXTRA)
    assert planner.select_cases(cases, None) == cases
    assert [case.case_id for case in planner.select_cases(cases, ["IV.1", "II.1"])] == [
        "IV.1",
        "II.1",
    ]
    with pytest.raises(SystemExit, match="unknown"):
        planner.select_cases(cases, ["IX.1"])
    with pytest.raises(SystemExit, match="duplicate"):
        planner.select_cases(cases, ["II.1", "II.1"])
    ledger = tmp_path / "ledger.sqlite3"
    ledger_settings = claude_settings().ledger
    assert planner.ledger_counts(ledger, ledger_settings) == {}
    # A profile without a claude block has no ledger settings, hence no cloud calls.
    assert planner.ledger_counts(ledger, None) == {}
    with sqlite3.connect(ledger) as connection:
        connection.execute("CREATE TABLE claude_call_reservations (role TEXT, state TEXT)")
        connection.executemany(
            "INSERT INTO claude_call_reservations VALUES (?, ?)",
            [("planner_primary", "completed")] * 2 + [("verifier", "reserved")],
        )
    connection.close()
    after = planner.ledger_counts(ledger, ledger_settings)
    assert after == {"planner_primary/completed": 2, "verifier/reserved": 1}
    assert planner.calls_between({}, after) == 3
    assert planner.ledger_counts(ledger, None) == {}
    assert not hasattr(planner, "TASK_CLAUDE_CALL_CEILING")


def test_planner_only_prints_the_attempt_detail_and_reads_it_against_the_prompt() -> None:
    """T-PLANNER-OBS: the paid diagnostic shows each issue, item and uncovered run as words."""

    import asyncio

    reply = json.loads(valid_payload(bad_source=True))
    reply["requirements"] = reply["requirements"][:1]
    content = json.dumps(reply)
    ledger = asyncio.run(run_service([content, content])).ledger
    described = planner.describe(ledger)
    evidence = described["evidence"]
    first = evidence["attempts"][0]
    assert first["detail"]["issue_count"] >= 1 and "attribution" in evidence
    assert set(evidence["attribution"]) >= {"deciding_attempt", "standing_ledger"}
    view = planner.detail_view(PROMPT, evidence)
    assert [row["label"] for row in view] == ["first", "repair"]
    codes = {issue["code"] for issue in view[0]["issues"]}
    assert "segment_uncovered" in codes and "excerpt_not_found" in codes
    segment = next(i for i in view[0]["issues"] if i["code"] == "segment_uncovered")
    assert segment["text"] == PROMPT
    unlocated = view[0]["items"][0]
    assert unlocated["text"] is None and unlocated["unlocated_length"] == len("blue collar")


def _kb_map(status: str = "confirmed") -> dict:
    return {
        "status": status,
        "language_groups": {"vi": ["vi"], "other": ["zh", "ja"]},
        "cases": {
            "q1": {"gold": "a, b|c", "forbid": ["d"], "lang": "vi"},
            "q2": {"gold": "none", "lang": "ja"},
        },
    }


def test_keyword_map_validation() -> None:
    folders = ["a", "b", "c", "d"]
    parsed = kb.validate_map(_kb_map(), ["q1", "q2"], folders)
    assert parsed["q1"] == {
        "gold": (("a",), ("b", "c")),
        "forbid": ("d",),
        "optional": (),
        "group": "vi",
    }
    assert parsed["q2"] == {"gold": (), "forbid": (), "optional": (), "group": "other"}
    optional = _kb_map()
    optional["cases"]["q2"]["optional"] = ["c"]
    assert kb.validate_map(optional, ["q1", "q2"], folders)["q2"]["optional"] == ("c",)
    for bad, message in ((["e"], "unknown folders"), (["a"], "optional"), (["d"], "optional")):
        broken = _kb_map()
        broken["cases"]["q1"]["optional"] = bad
        with pytest.raises(SystemExit, match=message):
            kb.validate_map(broken, ["q1", "q2"], folders)
    with pytest.raises(SystemExit, match="confirmed"):
        kb.validate_map(_kb_map("draft"), ["q1", "q2"], folders)
    with pytest.raises(SystemExit, match="exactly"):
        kb.validate_map(_kb_map(), ["q1"], folders)
    with pytest.raises(SystemExit, match="unknown folders"):
        kb.validate_map(_kb_map(), ["q1", "q2"], ["a", "b", "c"])
    clash = _kb_map()
    clash["cases"]["q1"]["forbid"] = ["a"]
    with pytest.raises(SystemExit, match="both gold and forbidden"):
        kb.validate_map(clash, ["q1", "q2"], folders)
    stray = _kb_map()
    stray["cases"]["q2"]["lang"] = "fr"
    with pytest.raises(SystemExit, match="no language group"):
        kb.validate_map(stray, ["q1", "q2"], folders)
    overlap = _kb_map()
    overlap["language_groups"]["vi"] = ["vi", "ja"]
    with pytest.raises(SystemExit, match="more than one"):
        kb.validate_map(overlap, ["q1", "q2"], folders)
    missing = _kb_map()
    del missing["language_groups"]
    with pytest.raises(SystemExit, match="language_groups"):
        kb.validate_map(missing, ["q1", "q2"], folders)


def test_score_case_drops_optional_folders() -> None:
    entry = {"gold": (("g",),), "forbid": ("f",), "optional": ("opt",), "group": "en"}
    ranked = [("opt", 0.9), ("g", 0.8), ("f", 0.5), ("x", 0.1)]
    row = kb.score_case(ranked, entry, [1])
    assert row["metrics"]["reciprocal_rank"] == 1.0
    assert row["metrics"]["recall_at"]["1"] == 1.0
    assert row["top5"][0] == ["opt", 0.9]
    plain = kb.score_case(ranked, {**entry, "optional": ()}, [1])
    assert plain["metrics"]["reciprocal_rank"] == 0.5
    assert plain["metrics"]["recall_at"]["1"] == 0.0


# The knowledge-base folders under data/requirement_experiment/database (data is untracked).
_KB_FOLDERS = (
    "Hon_trong_mai",
    "Vinh_ha_long",
    "ao_ngu_than_nam",
    "ao_ngu_than_nu",
    "ao_tu_than",
    "banh_bot_loc",
    "cau_vang",
    "hau_dong",
    "khan_dong",
    "landmark81",
    "luc_quan_da_chien_nam",
    "luc_quan_da_chien_nu",
    "luc_quan_mua_xuanhe_nam",
    "luc_quan_xuan_he_nu",
    "pho_bo",
    "quan_hieu_luc_quan",
)


def test_tracked_keyword_map_parses() -> None:
    raw = json.loads(_MAP.read_text(encoding="utf-8"))
    assert raw["status"] == "confirmed"
    parsed = kb.validate_map(raw, list(raw["cases"]), _KB_FOLDERS)
    assert len(parsed) == 70
    assert parsed["IV.17"]["optional"] == ("luc_quan_da_chien_nam", "luc_quan_da_chien_nu")
    assert len(parsed["II.11"]["gold"][1]) == 4


def test_kb_record_cosine_and_aggregate(tmp_path: Path) -> None:
    folder = tmp_path / "pho_bo"
    folder.mkdir()
    (folder / "infor.txt").write_text("﻿Phở bò\n\nMón ăn\nquốc dân\n", encoding="utf-8")
    assert kb.read_folder_record(folder) == ("Phở bò", "Món ăn quốc dân")
    (folder / "infor.txt").write_text("only a label\n", encoding="utf-8")
    with pytest.raises(ValueError, match="description"):
        kb.read_folder_record(folder)
    assert kb.cosine((1.0, 0.0), (1.0, 0.0)) == pytest.approx(1.0)
    assert kb.cosine((1.0, 0.0), (0.0, 2.0)) == pytest.approx(0.0)
    with pytest.raises(ValueError):
        kb.cosine((0.0, 0.0), (1.0, 0.0))
    ranked = [("a", 0.9), ("b", 0.2)]
    rows = [
        {"gold": [["a"]], "metrics": common.rank_metrics(ranked, (("a",),), (), [1])},
        {"gold": [], "metrics": common.rank_metrics(ranked, (), ("a",), [1])},
    ]
    rows[0]["group"], rows[1]["group"] = "vi", "other"
    grouped = kb.aggregate_by_group(rows, [1])
    assert set(grouped["by_language_group"]) == {"vi", "other"}
    assert grouped["by_language_group"]["other"]["gold_queries"] == 0
    summary = grouped["all"]
    assert summary["recall_at"] == {"1": 1.0} and summary["mrr"] == 1.0
    assert summary["none_top_score_max"] == 0.9 and summary["forbid_hit_queries"] == 1
    assert summary["mean_margin"] == pytest.approx(0.7) and summary["negative_margin_queries"] == 0


def test_label_page_escapes_text_and_omits_certain_lines(tmp_path: Path) -> None:
    root = tmp_path
    for relative in ("runs/x/one.png", "runs/x/two.png", "data/kb/sign.png", "data/kb/plain.png"):
        (root / relative).parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (4, 4)).save(root / relative)
    page_dir = root / "runs" / "labels"
    page_dir.mkdir()
    ground_truth = {
        "image_root": "data/kb",
        "images": [
            {
                "image_id": "sign",
                "path": "sign.png",
                "lines": [
                    {
                        "text": "<i>Phở</i>",
                        "lenient": "certain",
                        "strict": "uncertain",
                        "note": "n",
                    },
                    {"text": "CERTAIN-ONLY", "lenient": "certain", "strict": "certain"},
                ],
            },
            {
                "image_id": "plain",
                "path": "plain.png",
                "lines": [
                    {"text": "ALSO-CERTAIN", "lenient": "certain", "strict": "certain"},
                ],
            },
        ],
    }
    page = label.build_page(_rubric(), ground_truth, "r" * 64, "g" * 64, root, page_dir)
    assert "r3-a0-user-labels-v2" in page and "display_digest: DISPLAY" in page
    assert "A &lt;b&gt;cat&lt;/b&gt;" in page and "<b>cat</b>" not in page
    assert "&lt;i&gt;Phở&lt;/i&gt;" in page
    assert "CERTAIN-ONLY" not in page and "ALSO-CERTAIN" not in page
    assert 'src="../x/one.png"' in page and 'src="../../data/kb/sign.png"' in page
    assert page.count('type="radio"') == 2 * 3 * 3 + 3
    assert 'name="a|img-1|quality"' in page and 'name="b|sign|0|text"' in page
    (root / "runs/x/two.png").unlink()
    with pytest.raises(FileNotFoundError):
        label.build_page(_rubric(), ground_truth, "r" * 64, "g" * 64, root, page_dir)


def test_score_ocr_read_outputs(tmp_path: Path) -> None:
    path = tmp_path / "reader.jsonl"
    rows = [
        {"kind": "header"},
        {"kind": "image", "image_id": "a", "text": "TEXT", "error": None, "seconds": 2.0},
        {"kind": "image", "image_id": "b", "text": "", "error": None, "seconds": 1.0},
        {"kind": "image", "image_id": "c", "text": None, "error": "boom", "seconds": None},
    ]
    path.write_text("\n".join(json.dumps(row) for row in rows), encoding="utf-8")
    outputs, facts = score.read_outputs(path)
    assert outputs == {"a": "TEXT"}
    assert (
        facts["errors"],
        facts["seconds_total"],
        facts["seconds_max"],
        facts["images_with_text"],
    ) == (1, 3.0, 2.0, 1)


def test_ocr_legacy_ambiguity_stays_in_scoring_and_review_denominators(tmp_path: Path) -> None:
    reader = tmp_path / "reader.jsonl"
    rows = {
        "ambiguous_sign": {"text": "NONE", "reply": "NONE"},
        "ambiguous_empty": {"text": " NONE\n", "reply": " NONE\n"},
        "ordinary_ocr": {"text": "NONE"},
        "vlm_text": {"reply": '["NONE"]', "transcription": ["NONE"]},
        "vlm_no_text": {"reply": "[]", "transcription": []},
        "truncated": {"reply": "[]", "transcription": [], "finish_reason": "length"},
        "mismatched": {"reply": '["NONE"]', "transcription": []},
    }
    for image_id in ("vlm_text", "vlm_no_text", "truncated", "mismatched"):
        row = rows[image_id]
        row["reader_format"] = common.VLM_READER_FORMAT
        row.setdefault("finish_reason", "stop")
    _jsonl(reader, *({"kind": "image", "image_id": key, **row} for key, row in rows.items()))
    outputs, facts = score.read_outputs(reader)
    assert outputs == {"ordinary_ocr": "NONE", "vlm_text": ("NONE",)}
    assert facts["no_text_images"] == ["vlm_no_text"]
    assert facts["unverifiable_images"] == [
        "ambiguous_empty",
        "ambiguous_sign",
        "mismatched",
        "truncated",
    ]
    lines = _repeated_gt("NONE")["images"][0]["lines"]
    gt = {
        "images": [
            {"image_id": image_id, "lines": lines if image_id != "ambiguous_empty" else []}
            for image_id in rows
        ],
    }
    source = tmp_path / "gt.json"
    report_path = tmp_path / "scored.json"
    source.write_text(json.dumps(gt), encoding="utf-8")
    argv = [
        "--project-root",
        str(tmp_path),
        "--ground-truth",
        str(source),
        "--output",
        str(report_path),
        "--reader",
        "r",
        str(reader),
    ]
    assert score.main(argv) == 0
    strict = json.loads(report_path.read_text(encoding="utf-8"))["readers"]["r"]["strict"]
    assert (strict["scored_lines"], strict["found"], strict["unverifiable_lines"]) == (6, 2, 3)
    assert strict["images_in_ground_truth"] == 7
    outcomes = {image["image_id"]: image for image in strict["images"]}
    assert outcomes["ambiguous_sign"]["status"] == "unverifiable"
    assert outcomes["ambiguous_sign"]["missed"] == ["NONE"]
    assert outcomes["ambiguous_empty"]["status"] == "unverifiable"
    assert outcomes["vlm_no_text"]["status"] == "no_text"
    drift = boxes.drift(
        gt,
        "r",
        outputs,
        {"ambiguous_sign": {"text": "NONE"}},
        0.5,
        set(),
        unverifiable=facts["unverifiable_images"],
    )
    assert drift["unverifiable_images"] == facts["unverifiable_images"]
    assert drift["gained_lines"] == []


@pytest.mark.parametrize("reply", ['[""]', '["a\\nb"]', "[1]", "NONE", '["NONE"', "null"])
def test_vlm_transcription_refuses_unstructured_or_invalid_output(reply: str) -> None:
    assert common.decode_vlm_transcription(reply, "stop") is None


def test_score_ocr_cli_writes_lf_only(tmp_path: Path) -> None:
    # review F6: report bytes must not depend on the OS (CRLF on Windows without newline="\n")
    gt, reader, output = tmp_path / "gt.json", tmp_path / "r.jsonl", tmp_path / "score.json"
    gt.write_text(json.dumps(_gt()), encoding="utf-8")
    row = {"kind": "image", "image_id": "one", "text": "PHO BO\nPHO BO", "error": None}
    reader.write_text(json.dumps(row), encoding="utf-8")
    argv = ["--project-root", str(tmp_path), "--ground-truth", str(gt), "--output", str(output)]
    assert score.main([*argv, "--reader", "r", str(reader)]) == 0
    data = output.read_bytes()
    assert b"\n" in data and b"\r" not in data
    report = json.loads(data)
    assert report["readers"]["r"]["repeated_output_lines"] == [
        {"image_id": "one", "text": "PHO BO", "count": 2}
    ]


@given(st.integers(1, 64), st.integers(1, 64), st.integers(0, 32), st.integers(0, 32))
def test_pad_box_centres_on_canvas(width: int, height: int, extra_w: int, extra_h: int) -> None:
    canvas = (width + extra_w, height + extra_h)
    left, top, right, bottom = edit.pad_box(width, height, canvas)
    assert left + width + right == canvas[0] and top + height + bottom == canvas[1]
    assert 0 <= right - left <= 1 and 0 <= bottom - top <= 1


@given(st.integers(1, 4000), st.integers(1, 4000), st.integers(1, 2000), st.integers(1, 2000))
def test_fit_size_shrinks_only_and_fits(width: int, height: int, cw: int, ch: int) -> None:
    fitted = edit.fit_size(width, height, (cw, ch))
    assert fitted[0] <= max(1, min(width, cw)) and fitted[1] <= max(1, min(height, ch))
    if width <= cw and height <= ch:
        assert fitted == (width, height)


def test_fit_and_pad_writes_a_copy_only(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        edit.pad_box(10, 5, (9, 9))
    assert edit.fit_size(1300, 1300, (1536, 1120)) == (1120, 1120)
    assert edit.fit_size(1300, 1300, (1312, 1312)) == (1300, 1300)
    source = tmp_path / "src.png"
    image = Image.new("RGB", (2, 3), (10, 20, 30))
    image.putpixel((0, 0), (200, 0, 0))
    image.save(source)
    before = source.read_bytes()
    facts = edit.fit_and_pad(source, tmp_path / "pad.png", (5, 5))
    assert source.read_bytes() == before
    assert facts["padding_ltrb"] == [1, 1, 2, 1] and facts["padded_size"] == [5, 5]
    assert facts["fitted_size"] == [2, 3] and facts["resample"] is None
    with Image.open(tmp_path / "pad.png") as padded:
        assert padded.size == (5, 5)
        assert padded.getpixel((0, 0)) == (200, 0, 0)  # corner replicated from the edge
    with pytest.raises(FileExistsError):
        edit.fit_and_pad(source, tmp_path / "pad.png", (5, 5))
    Image.new("RGB", (8, 8), (10, 20, 30)).save(tmp_path / "big.png")
    facts = edit.fit_and_pad(tmp_path / "big.png", tmp_path / "wide.png", (6, 4))
    assert facts["fitted_size"] == [4, 4] and facts["resample"] == "lanczos"
    assert facts["padding_ltrb"] == [1, 0, 1, 0]
    with Image.open(tmp_path / "wide.png") as padded:
        assert padded.size == (6, 4)


def test_flux_stage_pins_the_child_to_this_package_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import argparse

    from image_correction.process_origin import PARENT_PACKAGE_ROOT, package_root

    launched: list[dict[str, object]] = []

    class ChildDouble:
        pid = 4242

        def wait(self, timeout: float) -> int:
            return 0

    def popen(command: list[str], **options: object) -> ChildDouble:
        launched.append({"command": command, **options})
        return ChildDouble()

    # Labelled double: no process starts; the call records how the child would be launched.
    monkeypatch.setattr(edit.subprocess, "Popen", popen)
    source = tmp_path / "in" / "source.png"
    source.parent.mkdir()
    output = tmp_path / "out" / "flux"
    output.mkdir(parents=True)
    args = argparse.Namespace(
        profile="configs/p.yaml", flux_route_id="flux2-klein", flux_timeout_seconds=5
    )
    result = edit.flux_stage(args, tmp_path, source, output, "a prompt")
    assert result["exit"] == 0 and result["pid"] == 4242
    (call,) = launched
    environment = call["env"]
    assert isinstance(environment, dict)
    assert environment[PARENT_PACKAGE_ROOT] == str(package_root())
    assert environment["PYTHONPATH"] == str(package_root())


def test_ocr_reader_environment_gate(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "root"
    root.mkdir()
    for name in (
        "HF_HOME",
        "HF_HUB_CACHE",
        "XDG_CACHE_HOME",
        "TORCH_HOME",
        "TEMP",
        "TMP",
        "MODEL_CACHE_DIR",
    ):
        monkeypatch.setenv(name, str(root / ".cache" / name.lower()))
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    assert set(readers.check_environment(root, "surya")) >= {"MODEL_CACHE_DIR", "TEMP"}
    monkeypatch.setenv("HF_HUB_OFFLINE", "0")
    with pytest.raises(SystemExit, match="HF_HUB_OFFLINE"):
        readers.check_environment(root, "paddleocr_vl")
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    monkeypatch.setenv("TEMP", str(tmp_path / "outside"))
    with pytest.raises(ValueError, match="outside the project root"):
        readers.check_environment(root, "paddleocr_vl")
    monkeypatch.delenv("MODEL_CACHE_DIR")
    monkeypatch.setenv("TEMP", str(root / "t"))
    with pytest.raises(SystemExit, match="MODEL_CACHE_DIR"):
        readers.check_environment(root, "surya")


@pytest.mark.parametrize(
    "module",
    [
        judge,
        planner,
        kb,
        label,
        score,
        edit,
        readers,
        agreement,
        review,
        confirm,
        positions,
        grounding,
    ],
)
def test_every_cli_value_is_required(
    module: ModuleType, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as raised:
        module.main([])
    assert raised.value.code == 2
    assert "required" in capsys.readouterr().err


def test_cli_refuses_non_positive_sizes(tmp_path: Path) -> None:
    base = ["--project-root", str(tmp_path), "--profile", "p", "--data-root", "d", "--out", "o"]
    with pytest.raises(SystemExit) as raised:
        kb.main(
            [
                *base,
                "--keyword-map",
                "m",
                "--backend",
                "qwen3",
                "--backend-family",
                "fixture_family",
                "--backend-factory",
                "image_correction.synthetic:Factory",
                "--encoder-api",
                "encode",
                "--ks",
                "0",
            ]
        )
    assert raised.value.code == 2
    sizes = ["--canvas", "1536", "0", "--flux-timeout-seconds", "1"]
    sizes += ["--reference-long-side", "1536"]
    with pytest.raises(SystemExit) as raised:
        edit.main(
            [*base, "--case-id", "x", "--flux-route-id", "r", *sizes, "--sample-seconds", "1"]
        )
    assert raised.value.code == 2
    assert not (tmp_path / "o").exists()


def test_clopper_pearson_known_values() -> None:
    # Closed forms at the edges; the k=5, n=10 interval is the textbook (0.1871, 0.8129).
    assert agreement.clopper_pearson(0, 10, 0.05) == pytest.approx((0.0, 1 - 0.025**0.1))
    assert agreement.clopper_pearson(10, 10, 0.05) == pytest.approx((0.025**0.1, 1.0))
    assert agreement.clopper_pearson(5, 10, 0.05) == pytest.approx((0.1871, 0.8129), abs=1e-4)
    assert agreement.one_sided(10, 10, 0.05)[0] == pytest.approx(0.05**0.1)


@given(st.integers(1, 120).flatmap(lambda n: st.tuples(st.integers(0, n), st.just(n))))
def test_clopper_pearson_solves_its_tail_equations(case: tuple[int, int]) -> None:
    k, n = case
    lower, upper = agreement.clopper_pearson(k, n, 0.05)
    assert 0 <= lower <= k / n <= upper <= 1
    if k:
        assert 1 - agreement.binomial_cdf(k - 1, n, lower) == pytest.approx(0.025, abs=1e-9)
    if k < n:
        assert agreement.binomial_cdf(k, n, upper) == pytest.approx(0.025, abs=1e-9)
    mirror = agreement.clopper_pearson(n - k, n, 0.05)
    assert (lower, upper) == pytest.approx((1 - mirror[1], 1 - mirror[0]), abs=1e-9)


@pytest.mark.parametrize(
    ("k", "n", "alpha"), [(1, 0, 0.05), (3, 2, 0.05), (-1, 2, 0.05), (1, 2, 1)]
)
def test_clopper_pearson_refuses_bad_input(k: int, n: int, alpha: float) -> None:
    with pytest.raises(ValueError):
        agreement.clopper_pearson(k, n, alpha)


def test_intent_follows_the_rubric_rule() -> None:
    assert agreement.intent(["pass", "pass"]) == "pass"
    assert agreement.intent(["pass", "unsure", "fail"]) == "fail"
    assert agreement.intent(["pass", "unsure"]) == "unsure"
    for bad in ([], ["pass", "yes"]):
        with pytest.raises(ValueError):
            agreement.intent(bad)


def test_judge_answers_count_failed_calls_as_unsure_and_refuse_duplicates() -> None:
    rows = [
        {"image_id": "i", "question_id": "r1", "answer": "pass", "error": None},
        {"image_id": "i", "question_id": "r2", "answer": "Pass.", "error": None},
        {"image_id": "i", "question_id": "r3", "answer": "fail", "error": "timeout"},
    ]
    assert agreement.judge_answers(rows) == {
        ("i", "r1"): "pass",
        ("i", "r2"): "unsure",
        ("i", "r3"): "unsure",
    }
    with pytest.raises(ValueError, match="duplicate"):
        agreement.judge_answers(rows + rows[:1])


_RUBRIC = {
    "cases": {"c": {"requirements": ["red shirt", "two dogs"]}},
    "images": [{"image_id": "x", "case": "c"}, {"image_id": "y", "case": "c"}],
}


def test_compare_excludes_unsure_and_lists_every_disagreement() -> None:
    judge_side = {
        ("x", "r1"): "pass",
        ("x", "r2"): "pass",
        ("x", "quality"): "fail",
        ("y", "r1"): "unsure",
        ("y", "r2"): "fail",
    }
    labels = {"a|x|0": "pass", "a|x|1": "fail", "a|x|quality": "pass", "a|y|0": "pass"}
    report = agreement.compare(_RUBRIC, judge_side, labels, 0.05, 0.85)
    requirements = report["requirements"]
    # x|0 agrees, x|1 is a false pass, y|0 and y|1 (unlabelled) are unsure.
    assert (requirements["items"], requirements["decided"], requirements["agree"]) == (4, 2, 1)
    assert (requirements["false_pass"], requirements["excluded_unsure"]) == (1, 2)
    assert requirements["verdict"] == "below" or requirements["verdict"] == "undetermined"
    assert [(d["image_id"], d["index"]) for d in report["disagreements"]["requirements"]] == [
        ("x", 1)
    ]
    assert report["disagreements"]["requirements"][0]["requirement"] == "two dogs"
    # Intent: x judge pass vs user fail; y judge fail vs user unsure (excluded).
    assert report["intent_met"]["decided"] == 1 and report["intent_met"]["agree"] == 0
    assert report["quality"]["decided"] == 1 and report["quality"]["false_reject"] == 1
    assert set(report["missing_or_unlabelled"]) == {"a|y|1", "a|y|quality"}


def test_tally_verdict_uses_one_sided_bounds() -> None:
    pairs = [{"judge": "pass", "user": "pass"}] * 60
    assert agreement._tally(pairs, 0.05, 0.85)["verdict"] == "meets"  # lower 0.951
    assert agreement._tally(pairs[:10], 0.05, 0.85)["verdict"] == "undetermined"  # 0.741
    wrong = [{"judge": "pass", "user": "fail"}] * 30 + pairs[:30]
    assert agreement._tally(wrong, 0.05, 0.85)["verdict"] == "below"
    assert agreement._tally([], 0.05, 0.85)["agreement"] is None


def test_agreement_cli_refuses_foreign_rubric_or_labels(tmp_path: Path) -> None:
    rubric = tmp_path / "rubric.json"
    rubric.write_text(json.dumps(_RUBRIC), encoding="utf-8")
    sha = common.sha256_file(rubric)
    labels = tmp_path / "labels.json"
    judge_file = tmp_path / "judge.jsonl"
    judge_file.write_text(
        json.dumps({"image_id": "x", "question_id": "r1", "answer": "pass"}) + "\n",
        encoding="utf-8",
    )
    base = ["--project-root", str(tmp_path), "--rubric", str(rubric), "--labels", str(labels)]
    base += ["--judge", str(judge_file), "--alpha", "0.05", "--target", "0.85"]
    base += ["--output", str(tmp_path / "out.json")]
    labels.write_text(json.dumps({"rubric_sha256": "0" * 64, "labels": {}}), encoding="utf-8")
    with pytest.raises(SystemExit, match="frozen sha256"):
        agreement.main([*base, "--rubric-sha256", "0" * 64 + "1"])
    with pytest.raises(SystemExit, match="labels were not made"):
        agreement.main([*base, "--rubric-sha256", sha])
    assert not (tmp_path / "out.json").exists()
    labels.write_text(
        json.dumps({"rubric_sha256": sha, "labels": {"a|x|0": "pass"}}), encoding="utf-8"
    )
    assert agreement.main([*base, "--rubric-sha256", sha]) == 0
    written = json.loads((tmp_path / "out.json").read_text(encoding="utf-8"))
    assert written["requirements"]["agree"] == 1 and written["labels_sha256"]
    assert written["label_evidence"] == "legacy" and written["requirements"]["verdict"] == "legacy"
    with pytest.raises(SystemExit) as raised:
        agreement.main([*base, "--rubric-sha256", sha, "--alpha", "1"])
    assert raised.value.code == 2

    shown = tmp_path / "shown.png"
    shown.write_bytes(b"reviewed")
    images = [item | {"path": shown.name} for item in _RUBRIC["images"]]
    rubric.write_text(json.dumps(_RUBRIC | {"images": images}), encoding="utf-8")
    sha = common.sha256_file(rubric)
    labels.write_text(
        json.dumps(
            {
                "schema": label.PART_A_LABEL_SCHEMA,
                "rubric_sha256": sha,
                "display_digest": label.part_a_display_digest(tmp_path, sha, images),
                "labels": {"a|x|0": "pass"},
            }
        ),
        encoding="utf-8",
    )
    assert agreement.main([*base, "--rubric-sha256", sha]) == 0
    shown.write_bytes(b"replaced")
    with pytest.raises(SystemExit, match="do not bind the current Part A display"):
        agreement.main([*base, "--rubric-sha256", sha])


def _gt_line(text: str, lenient: str, strict: str) -> dict[str, str]:
    return {"text": text, "lenient": lenient, "strict": strict}


_GT = {
    "images": [
        {
            "image_id": "p",
            "lines": [
                _gt_line("Bernie", "certain", "certain"),
                _gt_line("Baby Fashion", "certain", "certain"),
                _gt_line("BERNIE KIDS", "certain", "uncertain"),
                _gt_line("Hồng Hạnh", "certain", "uncertain"),
                _gt_line("[Han-Nom calligraphy]", "uncertain", "uncertain"),
                _gt_line("PHAN TÙNG", "uncertain", "uncertain"),
                _gt_line("Sơn Cường", "uncertain", "uncertain"),
            ],
        }
    ]
}


def test_build_v2_applies_each_label_kind() -> None:
    labels = {
        "b|p|2": "wrong",
        "b|p|2|text": "BERNIE \\n Baby Fashion",
        "b|p|3": "correct",
        "b|p|4": "correct",
        "b|p|5": "illegible",
    }
    v2, changes = review.build_v2(_GT, labels, "v1sha", set())
    lines = [(line["text"], line["lenient"], line["strict"]) for line in v2["images"][0]["lines"]]
    assert lines == [
        ("Bernie", "certain", "certain"),
        ("Baby Fashion", "certain", "certain"),
        ("BERNIE", "duplicate", "certain"),  # same as Bernie without case only
        ("Hồng Hạnh", "certain", "certain"),
        ("[Han-Nom calligraphy]", "placeholder", "placeholder"),
        ("PHAN TÙNG", "low_legibility", "low_legibility"),
        ("Sơn Cường", "uncertain", "uncertain"),  # unlabelled stays uncertain
    ]
    assert changes[0]["merged_duplicates"] == ["Baby Fashion"]
    assert changes[0]["user_text"] == "BERNIE \\n Baby Fashion"
    assert changes[3]["low_legibility"] is True and "b|p|5" in v2["origin"]
    assert "v1sha" in v2["origin"] and _GT["images"][0]["lines"][2]["text"] == "BERNIE KIDS"
    assert common.score_reader(v2, {"p": "BERNIE"}, "strict")["scored_lines"] == 4
    view = review.with_low_legibility(v2)
    assert common.score_reader(view, {"p": "PHAN TUNG"}, "lenient")["scored_lines"] == 4
    assert common.score_reader(view, {"p": "PHAN TÙNG"}, "strict")["found"] == 1
    assert v2["images"][0]["lines"][5]["strict"] == "low_legibility"  # the view is a copy


def test_build_v2_keeps_the_user_text_verbatim_and_flags_low_legibility() -> None:
    labels = {"b|p|6": "wrong", "b|p|6|text": "Ự HAO \\n Sơn Cường 16"}
    v2, changes = review.build_v2(_GT, labels, "v1sha", {"b|p|6"})
    added = v2["images"][0]["lines"][6:]
    assert [line["text"] for line in added] == ["Ự HAO", "Sơn Cường 16"]
    assert all(line["strict"] == line["lenient"] == "low_legibility" for line in added)
    assert all(line["low_legibility"] for line in added)
    view_lines = review.with_low_legibility(v2)["images"][0]["lines"][6:]
    assert [line["strict"] for line in view_lines] == ["certain", "certain"]
    assert changes[0]["v2_lines"][1]["text"] == "Sơn Cường 16"
    v2, _ = review.build_v2(_GT, labels, "v1sha", set())
    assert v2["images"][0]["lines"][7]["strict"] == "certain"


def test_build_v2_dedupes_across_two_corrections_of_one_image() -> None:
    labels = {"b|p|5": "wrong", "b|p|5|text": "NEW", "b|p|6": "wrong", "b|p|6|text": "new"}
    v2, changes = review.build_v2(_GT, labels, "v1sha", set())
    texts = [(line["text"], line["lenient"]) for line in v2["images"][0]["lines"]]
    assert ("NEW", "certain") in texts and ("new", "duplicate") in texts
    labels = {"b|p|5": "wrong", "b|p|5|text": "NEW", "b|p|6": "wrong", "b|p|6|text": "NEW"}
    _, changes = review.build_v2(_GT, labels, "v1sha", set())
    assert changes[1]["v2_lines"] == [] and changes[1]["merged_duplicates"] == ["NEW"]


@pytest.mark.parametrize(
    ("labels", "low", "message"),
    [
        ({"b|p|0": "correct"}, set(), "not uncertain"),
        ({"b|p|5": "wrong"}, set(), "without the right text"),
        ({"b|p|5": "wrong", "b|p|5|text": " \\n "}, set(), "without the right text"),
        ({"b|p|5": "maybe"}, set(), "unknown label"),
        ({"b|p|9": "correct"}, set(), "does not have"),
        ({"b|q|0": "correct"}, set(), "does not have"),
        ({}, {"b|p|9"}, "does not have"),
        ({}, {"b|p|5|text"}, "does not have"),
        ({}, {"b|p|6"}, "needs a user label"),
    ],
)
def test_build_v2_refuses_labels_that_do_not_fit(
    labels: dict[str, str], low: set[str], message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        review.build_v2(_GT, labels, "v1sha", low)


def test_missing_candidates_lists_only_text_the_ground_truth_lacks() -> None:
    v2, _ = review.build_v2(_GT, {"b|p|4": "correct"}, "v1sha", set())
    outputs = {
        "surya": {"p": "Bernie<br>BERNIE KIDS\nHồng Hạnh\n書\n漢字文\nBaby"},
        "vlm": {"p": "bernie kids", "other": "x"},
    }
    rows, misreads = review.missing_candidates(v2, outputs, 0.5)
    # "BERNIE KIDS" is in v1 only as the line itself, so it is not a candidate here; the
    # placeholder never counts as known text, so the Han-Nom reading is listed.
    assert [row["lenient_form"] for row in rows] == ["漢字文"] and misreads == []
    assert rows[0]["readers"] == {"surya": "漢字文"} and rows[0]["similarity"] < 0.5
    shrunk, _ = review.build_v2(
        _GT, {"b|p|2": "wrong", "b|p|2|text": "BERNIE \\n Baby Fashion"}, "v1sha", set()
    )
    rows, _ = review.missing_candidates(shrunk, outputs, 0.5)
    kids = [row for row in rows if row["lenient_form"] == "berniekids"]
    assert kids and kids[0]["readers"] == {"surya": "BERNIE KIDS", "vlm": "bernie kids"}
    assert kids[0]["unmatched"] == "kids"
    # A reader line made only of known lines, or of a fragment of one, is not a candidate.
    only_known = {"r": {"p": "Bernie Baby Fashion\nFashi\n<b>Bernie</b>"}}
    assert review.missing_candidates(shrunk, only_known, 0.5) == ([], [])
    rows, misreads = review.missing_candidates(shrunk, {"r": {"p": "NONE"}}, 0.5)
    assert [row["readers"] for row in rows] == [{"r": "NONE"}] and misreads == []


def test_missing_candidates_split_misreads_by_similarity() -> None:
    outputs = {"r": {"p": "Hong Hanb\nTANKING CO"}}
    new, misreads = review.missing_candidates(_GT, outputs, 0.8)
    assert [row["unmatched"] for row in misreads] == ["honghanb"]  # 7/8 like honghanh
    assert misreads[0]["nearest_ground_truth"] == "honghanh"
    assert misreads[0]["similarity"] == pytest.approx(0.875)
    assert [row["unmatched"] for row in new] == ["tankingco"]
    new, misreads = review.missing_candidates(_GT, outputs, 0.9)
    assert len(new) == 2 and misreads == []
    new, _ = review.missing_candidates(_GT, {"r": {"unknown": "ABC"}}, 0.5)
    assert new[0]["nearest_ground_truth"] is None and new[0]["similarity"] == 0.0


def test_reader_lines_preserve_literal_none_in_both_formats() -> None:
    assert review.reader_lines("<b>300</b><br/>A <i>b</i>\n NONE \n\nNONE!") == [
        "300",
        "A b",
        "NONE",
        "NONE!",
    ]
    assert review.reader_lines(("NONE", "<b>sign</b>")) == ["NONE", "<b>sign</b>"]
    assert common.decode_vlm_transcription('["NONE"]', "stop") == ["NONE"]
    assert common.decode_vlm_transcription("[]", "stop") == []
    assert review.similarity("", "") == 1.0 and review.similarity("ab", "") == 0.0


def test_text_without_ground_truth_needs_every_reader() -> None:
    script_only = {"image_id": "s", "lines": [_gt_line("[seal]", "placeholder", "placeholder")]}
    gt = {"images": [_GT["images"][0], {"image_id": "e", "lines": []}, script_only]}
    outputs = {"a": {"p": "t", "e": "t", "f": "t", "s": "t"}, "b": {"e": "t", "f": "t", "s": "t"}}
    assert review.text_without_ground_truth(gt, outputs) == ["e", "f", "s"]
    outputs["b"]["s"] = ""
    assert review.text_without_ground_truth(gt, outputs) == ["e", "f"]
    assert review.text_without_ground_truth(gt, {}) == []


def test_ocr_review_cli_refuses_labels_for_another_ground_truth(tmp_path: Path) -> None:
    gt = tmp_path / "gt.json"
    gt.write_text(json.dumps(_GT), encoding="utf-8")
    labels = tmp_path / "labels.json"
    reader_file = tmp_path / "r.jsonl"
    row = {"kind": "image", "image_id": "p", "text": "Bernie\nXYZ", "error": None}
    reader_file.write_text(json.dumps(row) + "\n", encoding="utf-8")
    argv = ["--project-root", str(tmp_path), "--ground-truth", str(gt), "--labels", str(labels)]
    argv += ["--reader", "surya", str(reader_file), "--out-dir", str(tmp_path / "o")]
    for bad in ("0", "1.5"):
        with pytest.raises(SystemExit) as raised:
            review.main([*argv, "--low-legibility", "--misread-similarity", bad])
        assert raised.value.code == 2
    argv += ["--misread-similarity", "0.5"]
    labels.write_text(json.dumps({"ground_truth_sha256": "0" * 64, "labels": {}}), "utf-8")
    with pytest.raises(SystemExit, match="not made against"):
        review.main([*argv, "--low-legibility"])
    assert not (tmp_path / "o").exists()
    sha = common.sha256_file(gt)
    labels.write_text(
        json.dumps(
            {
                "ground_truth_sha256": sha,
                "labels": {"b|p|5": "illegible", "b|p|6": "wrong", "b|p|6|text": "Sơn"},
            }
        ),
        "utf-8",
    )
    with pytest.raises(ValueError, match="needs a user label"):
        review.main([*argv, "--low-legibility", "b|p|3"])
    assert not (tmp_path / "o").exists()
    assert review.main([*argv, "--low-legibility", "b|p|6"]) == 0
    result = json.loads((tmp_path / "o" / "review.json").read_text(encoding="utf-8"))
    assert result["v1_sha256"] == sha and result["missing_candidates"][0]["lenient_form"] == "xyz"
    written = json.loads((tmp_path / "o" / "ocr-ground-truth-v2.json").read_text("utf-8"))
    assert [line["strict"] for line in written["images"][0]["lines"][5:]] == [
        "low_legibility",
        "low_legibility",
    ]
    assert b"\r\n" not in (tmp_path / "o" / "ocr-ground-truth-v2.json").read_bytes()
    view_name = "ocr-ground-truth-v2-with-low-legibility.json"
    view = json.loads((tmp_path / "o" / view_name).read_text("utf-8"))
    assert view["images"][0]["lines"][6]["strict"] == "certain"
    with pytest.raises(FileExistsError):
        review.main([*argv, "--low-legibility"])


def _candidate(form: str, **readers: str) -> dict[str, object]:
    return {"image_id": "p", "lenient_form": form, "readers": readers}


_CANDIDATES = [
    _candidate("xuong", surya="Xuong", vlm="XUONG"),
    _candidate("tanmid0", surya="TANMID0"),
    _candidate("abc", surya="abc"),
    _candidate("def", surya="def"),
    _candidate("ghi", surya="ghi"),
]


def _jsonl(path: Path, *rows: dict[str, object]) -> Path:
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), "utf-8")
    return path


def _boxed_line(text: str, box: list[float]) -> dict[str, object]:
    return {"text": text, "bbox": box}


# Surya-like re-run of image p at half size (100x50 input for the 200x100 image).
_RERUN_LINES = [
    _boxed_line("Xuong", [10, 10, 30, 20]),
    _boxed_line("<b>Bernie</b> KIDS", [40, 10, 60, 20]),
    _boxed_line("Hong Hanb", [10, 30, 40, 40]),
    _boxed_line("NEWTEXT", [50, 30, 90, 40]),
]


def _box_runs(tmp_path: Path) -> tuple[Path, Path]:
    header = {"kind": "header"}
    rerun = {"kind": "image", "image_id": "p", "input_size": [100, 50], "error": None}
    rerun["text"] = "\n".join(line["text"] for line in _RERUN_LINES)
    rerun["lines"] = _RERUN_LINES
    stored = {"kind": "image", "image_id": "p", "text": "Xuong\nTANMID0\nabc\ndef\nghi"}
    stored["text"] += "\nHong Hanb"
    return (
        _jsonl(tmp_path / "rerun.jsonl", header, rerun),
        _jsonl(tmp_path / "stored.jsonl", header, {**stored, "error": None, "seconds": 1}),
    )


def test_line_records_keep_surya_text_box_and_confidence() -> None:
    from types import SimpleNamespace

    line = SimpleNamespace(
        text="Phở", polygon=[[1.234, 2.0], [9.0, 2.0], [9.0, 5.555], [1.234, 5.555]]
    )
    line.bbox, line.confidence = [1.234, 2.0, 9.0, 5.555], 0.987654
    blank = SimpleNamespace(text="", polygon=[[0, 0]] * 4, bbox=[0, 0, 0, 0], confidence=None)
    assert readers.line_records([line, blank]) == [
        {
            "text": "Phở",
            "polygon": [[1.23, 2.0], [9.0, 2.0], [9.0, 5.55], [1.23, 5.55]],
            "bbox": [1.23, 2.0, 9.0, 5.55],
            "confidence": 0.9877,
        },
        {"text": "", "polygon": [[0, 0]] * 4, "bbox": [0, 0, 0, 0], "confidence": None},
    ]


def test_boxes_match_by_reader_and_exact_text(tmp_path: Path) -> None:
    rerun, _ = _box_runs(tmp_path)
    boxed = {"surya": boxes.read_boxed(rerun)}
    lines = boxed["surya"]["p"]["lines"]
    assert boxes.boxes_for_text(lines, "Bernie KIDS") == [[40, 10, 60, 20]]  # markup removed
    assert boxes.boxes_for_text(lines, "xuong") == []  # exact text, not the lenient form
    twice = [*lines, _boxed_line("Xuong", [0, 0, 5, 5])]
    assert boxes.boxes_for_text(twice, "Xuong") == [[10, 10, 30, 20], [0, 0, 5, 5]]
    assert boxes.boxes_for_ground_truth(lines, "Bernie") == [[40, 10, 60, 20]]  # contained
    assert boxes.boxes_for_ground_truth(lines, "Hồng Hạnh") == []
    assert boxes.boxes_for_ground_truth(lines, "...") == []  # empty lenient form
    located = boxes.locate(_CANDIDATES[:2], {**boxed, "absent_reader": {}})
    assert located[0]["readers"]["surya"] == {
        "text": "Xuong",
        "status": "found",
        "boxes": [[10, 10, 30, 20]],
        "input_size": [100, 50],
    }
    assert located[0]["readers"]["vlm"]["status"] == "no_boxes"
    assert located[1]["readers"]["surya"]["status"] == "not_reproduced"
    no_lines = {"surya": {"p": {**boxed["surya"]["p"], "lines": None}}}
    assert boxes.locate(_CANDIDATES[:1], no_lines)[0]["readers"]["surya"]["status"] == "no_boxes"
    _jsonl(tmp_path / "dup.jsonl", *[{"kind": "image", "image_id": "p", "input_size": [1, 1]}] * 2)
    with pytest.raises(ValueError, match="duplicate"):
        boxes.read_boxed(tmp_path / "dup.jsonl")


def test_drift_reports_lost_and_gained_lines_only(tmp_path: Path) -> None:
    rerun, stored = _box_runs(tmp_path)
    report = boxes.drift(
        _GT,
        "surya",
        score.read_outputs(stored)[0],
        boxes.read_boxed(rerun),
        0.5,
        {"p|xuong"},
    )
    assert report["images_with_changed_text"] == ["p"]
    assert [row["text"] for row in report["lost_lines"]] == ["TANMID0", "abc", "def", "ghi"]
    assert [row["text"] for row in report["gained_lines"]] == ["Bernie KIDS", "NEWTEXT"]
    gained = report["gained_candidates"]
    assert [(row["lenient_form"], row["already_listed"]) for row in gained] == [("newtext", False)]
    same = boxes.drift(_GT, "surya", {"p": "Xuong"}, {"p": {"text": "Xuong"}}, 0.5, set())
    assert same["images_with_changed_text"] == same["lost_lines"] == same["gained_lines"] == []


def test_scale_box_and_crop_window_math() -> None:
    assert boxes.scale_box([10, 10, 30, 20], [100, 50], [200, 100]) == [20, 20, 60, 40]
    assert boxes.scale_box([10, 10, 30, 20], [100, 50], [300, 100]) == [30, 20, 90, 40]
    # pad 0.5 x height 20 = 10 px each side; 40 px tall -> x3 to reach 120 px
    assert boxes.crop_window([20, 20, 60, 40], (200, 100), 0.5, 120, 6) == ((10, 10, 70, 50), 3)
    # clamped at the image edges; the cap limits the upscale
    assert boxes.crop_window([0, 95, 30, 100], (200, 100), 1, 120, 6) == ((0, 90, 35, 100), 6)
    # a crop already taller than the target is never shrunk
    assert boxes.crop_window([0, 0, 50, 90], (200, 100), 0, 40, 6) == ((0, 0, 50, 90), 1)
    # fractional box edges round outwards; a zero-height box still gets padding
    assert boxes.crop_window([1.5, 4.0, 2.5, 4.0], (10, 10), 1, 1, 6) == ((0, 3, 4, 5), 1)
    with pytest.raises(ValueError, match="malformed"):
        boxes.crop_window([5, 5, 1, 9], (10, 10), 0, 1, 1)
    with pytest.raises(ValueError, match="outside"):
        boxes.crop_window([20, 20, 30, 30], (10, 10), 0, 1, 1)
    image = Image.new("RGB", (200, 100), "white")
    image.putpixel((10, 10), (255, 0, 0))
    assert boxes.crop_image(image, (10, 10, 70, 50), 3).size == (180, 120)
    same = boxes.crop_image(image, (10, 10, 70, 50), 1)
    assert same.size == (60, 40) and same.getpixel((0, 0)) == (255, 0, 0)


def test_text_confirm_page_and_apply(tmp_path: Path) -> None:
    (tmp_path / "imgs").mkdir()
    Image.new("RGB", (40, 30), "blue").save(tmp_path / "imgs" / "q.PNG", format="PNG")
    Image.new("RGB", (200, 100), "white").save(tmp_path / "imgs" / "p.jpg", format="JPEG")
    q_bytes = (tmp_path / "imgs" / "q.PNG").read_bytes()
    p_sha = common.sha256_file(tmp_path / "imgs" / "p.jpg")
    v2, _ = review.build_v2(_GT, {}, "v1sha", set())
    v2["image_root"] = "imgs"
    other = {
        "image_id": "q",
        "path": "q.PNG",
        "sha256": hashlib.sha256(q_bytes).hexdigest(),
        "lines": [_gt_line("ONLY", "certain", "certain")],
    }
    v2["images"][0].update(path="p.jpg", sha256=p_sha)
    v2["images"].insert(0, other)  # q first: the card with candidates must still come first
    misread = {**_candidate("honghanb", surya="Hong Hanb"), "nearest_ground_truth": "honghanh"}
    misread["similarity"] = 0.875
    vlm_only = _candidate("zuo", vlm="ZUO")  # placed only by the VLM grounding run
    doc = {"missing_candidates": [*_CANDIDATES, vlm_only], "likely_misreads": [misread]}
    gt_path, review_path = tmp_path / "v2.json", tmp_path / "review.json"
    gt_path.write_text(json.dumps(v2, ensure_ascii=False), "utf-8")
    review_path.write_text(json.dumps(doc, ensure_ascii=False), "utf-8")
    gt_sha, review_sha = common.sha256_file(gt_path), common.sha256_file(review_path)
    base = ["--project-root", str(tmp_path), "--ground-truth", str(gt_path)]
    base += ["--ground-truth-sha256", gt_sha, "--review", str(review_path)]
    base += ["--review-sha256", review_sha]
    rerun, stored = _box_runs(tmp_path)
    crops = ["--crop-padding", "0.5", "--crop-min-height", "120", "--crop-max-scale", "6"]
    runs = ["--boxed-reader", "surya", str(rerun), "--stored-reader", "surya", str(stored)]
    runs += [*crops, "--misread-similarity", "0.5"]
    # the VLM grounding run read "ZU0" (similarity 0.667 to "zuo", 0.2 to "xuong") and "QQQQ"
    vlm_lines = [_boxed_line("ZU0", [50, 10, 70, 20]), _boxed_line("QQQQ", [0, 40, 10, 50])]
    vlm_run = _jsonl(
        tmp_path / "vlm.jsonl",
        {"kind": "header"},
        {"kind": "image", "image_id": "p", "input_size": [100, 50], "lines": vlm_lines},
    )
    runs += ["--position-reader", "vlm", "VLM grounding run", str(vlm_run)]
    runs += ["--position-similarity", "0.6"]
    for bad in (["--position-similarity", "0"], ["--position-reader", "vlm", "x", str(vlm_run)]):
        with pytest.raises(SystemExit) as raised:
            confirm.main(["page", *base, *runs, *bad, "--out-dir", str(tmp_path / "x")])
        assert raised.value.code == 2
    with pytest.raises(SystemExit, match="frozen sha256"):
        confirm.main(
            ["page", *base[:5], "0" * 64, *base[6:], *runs, "--out-dir", str(tmp_path / "x")]
        )
    for bad in (["--crop-padding", "-1"], ["--crop-max-scale", "0.5"], ["--crop-min-height", "0"]):
        with pytest.raises(SystemExit) as raised:
            confirm.main(["page", *base, *runs, *bad, "--out-dir", str(tmp_path / "x")])
        assert raised.value.code == 2
    other_reader = ["--stored-reader", "paddle", str(stored)]
    with pytest.raises(SystemExit) as raised:
        confirm.main(["page", *base, *runs, *other_reader, "--out-dir", str(tmp_path / "x")])
    assert raised.value.code == 2 and not (tmp_path / "x").exists()
    assert confirm.main(["page", *base, *runs, "--out-dir", str(tmp_path / "page")]) == 0
    raw = (tmp_path / "page" / "index.html").read_bytes()
    page = raw.decode("utf-8")
    assert b"\r\n" not in raw and "http" not in page and "<script src" not in page
    assert page.index("<h3>p</h3>") < page.index("<h3>q</h3>")
    assert page.count('data-candidate="') == 6 and 'data-candidate="p|xuong"' in page
    assert all(label in page for _, label in confirm.CHOICES)
    assert page.count("<details>") == 1 and "Hong Hanb" in page.split("Hồng Hạnh")[1]
    assert gt_sha in page and review_sha in page and review.CONFIRM_SCHEMA in page
    assert "localStorage" in page and "try {" in page and 'id="import"' in page
    assert (tmp_path / "page" / "images" / "q.png").read_bytes() == q_bytes
    # candidate #1 found by Surya: numbered box in original pixels, crop beside the buttons
    assert '<g class="cand c1"><rect class="cand" x="20.0" y="20.0" width="40.0" ' in page
    assert ">1</text></g>" in page and 'src="crops/c1-1.png"' in page
    with Image.open(tmp_path / "page" / "crops" / "c1-1.png") as crop:
        assert crop.size == (180, 120)
    assert page.count('<g class="cand') == 2  # #2-#5 are not in the re-run; #6 is placed
    assert page.count("no position (surya re-run no longer returns this text)") == 4
    note = "no position (vlm has no boxes); position run: unmatched (similarity 0.2, best &#x27;ZU0"
    assert note in page
    assert (
        "position from VLM grounding run (vlm read &#x27;ZU0&#x27; there, similarity 0.667)" in page
    )
    # ZU0 at [50, 10, 70, 20] of the 100x50 input -> x2 on the 200x100 image
    assert '<g class="cand c6"><rect class="cand" x="100.0" y="20.0" width="40.0" ' in page
    # one reader line holds two ground-truth lines: Bernie and BERNIE KIDS
    assert page.count('<rect class="v2"') == 2 and "in ground truth: BERNIE KIDS" in page
    assert page.count('<rect class="mis"') == 1 and 'src="crops/m1-1.png"' in page
    assert '<a href="images/p.jpg" target="_blank"' in page and 'viewBox="0 0 200 100"' in page
    record = json.loads((tmp_path / "page" / "boxes.json").read_text("utf-8"))
    assert record["review_sha256"] == review_sha and record["crop"]["min_height"] == 120
    assert record["candidates"][0]["readers"]["surya"]["status"] == "found"
    assert [row["lenient_form"] for row in record["drift"][0]["gained_candidates"]] == ["newtext"]
    assert record["position_similarity"] == 0.6
    assert record["position_readers"]["vlm"]["sha256"] == common.sha256_file(vlm_run)
    assert record["candidates"][5]["readers"]["vlm"]["status"] == "matched"
    answers = tmp_path / "answers.json"
    filled = {
        "schema": review.CONFIRM_SCHEMA,
        "ground_truth_sha256": gt_sha,
        "review_sha256": review_sha,
        "candidates": {
            "p|xuong": {"answer": "present", "text": ""},
            "p|abc": {"answer": "absent", "text": "ABC"},
        },
        "missing_text": {},
    }
    answers.write_text(json.dumps(filled, ensure_ascii=False), "utf-8")
    answers_sha = common.sha256_file(answers)
    meaning = tmp_path / "interpretation.json"
    meaning.write_text(
        json.dumps(
            {
                "schema": v3mod.INTERPRETATION_SCHEMA,
                "confirmation_sha256": answers_sha,
                "overlap_iou": 0.3,
                "candidate_fields": {"p|abc": {"use": "true_text_at_box"}},
                "missing_text": {},
            }
        ),
        "utf-8",
    )
    apply = ["apply", *base, "--confirmation", str(answers), "--interpretation", str(meaning)]
    apply += ["--boxed-reader", "surya", str(rerun)]
    with pytest.raises(SystemExit, match="frozen sha256"):
        confirm.main([*apply, "--confirmation-sha256", "0" * 64, "--out-dir", str(tmp_path / "x")])
    apply += ["--confirmation-sha256", answers_sha, "--out-dir", str(tmp_path / "v3")]
    assert confirm.main(apply) == 0
    v3 = json.loads((tmp_path / "v3" / "ocr-ground-truth-v3.json").read_text("utf-8"))
    # "abc" is not in the re-run: the user's text is added without a position
    assert [(line["text"], line.get("position")) for line in v3["images"][1]["lines"][-2:]] == [
        ("Xuong", None),
        ("ABC", None),
    ]
    flagged = json.loads(
        (tmp_path / "v3" / "ocr-ground-truth-v3-with-flagged.json").read_text("utf-8")
    )
    assert flagged["schema"] == "r3-a0-ocr-ground-truth-v3-with-flagged"
    assert (tmp_path / "v3" / "text-confirm-report.json").is_file()
    with pytest.raises(FileExistsError):
        confirm.main(apply)
    (tmp_path / "imgs" / "q.PNG").write_bytes(b"changed")
    with pytest.raises(ValueError, match="do not match"):
        confirm.main(["page", *base, *runs, "--out-dir", str(tmp_path / "page2")])


def _locs(*values: int) -> str:
    return "".join(f"<|LOC_{v}|>" for v in values)


def test_parse_spotting_lines_and_rejections() -> None:
    raw = "\n".join(
        [
            "Phở 20" + _locs(100, 200, 300, 200, 300, 400, 100, 400),
            "short" + _locs(1, 2),
            "big" + _locs(0, 0, 1001, 0, 1001, 10, 0, 10),
            "  " + _locs(0, 0, 10, 0, 10, 10, 0, 10),
            "flat" + _locs(0, 5, 10, 5, 10, 5, 0, 5),
            "nine" + _locs(1, 1, 9, 1, 9, 9, 1, 9, 9),
            "",
            "no tokens at all",
        ]
    )
    lines, rejected = positions.parse_spotting(raw + "</s>", (200, 100), 1000)
    assert lines == [
        {
            "text": "Phở 20",
            "polygon": [[20.0, 20.0], [60.0, 20.0], [60.0, 40.0], [20.0, 40.0]],
            "bbox": [20.0, 20.0, 60.0, 40.0],
            "confidence": None,
        }
    ]
    assert [row["reason"] for row in rejected] == [
        "2 location tokens; need exactly 8, all after the text",
        "coordinate outside 0..1000",
        "no text before the location tokens",
        "degenerate box (zero width or height)",
        "9 location tokens; need exactly 8, all after the text",
        "0 location tokens; need exactly 8, all after the text",
    ]
    assert positions.parse_spotting("</s>", (10, 10), 1000) == ([], [])


_SEGMENT_TEXT = st.text(alphabet="ab 漢<|>_LOC", max_size=6)


@given(
    st.lists(
        st.tuples(_SEGMENT_TEXT, st.lists(st.integers(0, 1100), max_size=10)),
        max_size=6,
    ),
    st.integers(1, 2000),
    st.integers(1, 2000),
)
def test_parse_spotting_accounts_for_every_segment(
    segments: list[tuple[str, list[int]]], width: int, height: int
) -> None:
    raw = "\n".join(text + _locs(*values) for text, values in segments)
    lines, rejected = positions.parse_spotting(raw, (width, height), 1000)
    assert len(lines) + len(rejected) == sum(1 for s in raw.split("\n") if s.strip())
    for line in lines:
        x1, y1, x2, y2 = line["bbox"]
        assert 0 <= x1 < x2 <= width and 0 <= y1 < y2 <= height
        assert line["text"] and "<|LOC_" not in line["text"]


def test_parse_grounding_salvages_and_rejects() -> None:
    items = [
        {"bbox_2d": [100, 200, 300, 400], "text_content": " Phở "},
        {"bbox_2d": [1, 2, 3], "text_content": "x"},
        {"bbox_2d": [True, 0, 10, 10], "text_content": "b"},
        {"bbox_2d": [0, 0, 1001, 10], "text_content": "c"},
        {"bbox_2d": [50, 50, 50, 60], "text_content": "d"},
        {"bbox_2d": [0, 0, 10, 10]},
        "loose",
    ]
    reply = "```json\n" + json.dumps(items, ensure_ascii=False) + "\n```"
    lines, rejected = positions.parse_grounding(reply, (200, 100), 1000)
    assert [(line["text"], line["bbox"]) for line in lines] == [("Phở", [20.0, 20.0, 60.0, 40.0])]
    assert lines[0]["polygon"] == [[20.0, 20.0], [60.0, 20.0], [60.0, 40.0], [20.0, 40.0]]
    assert [row["reason"] for row in rejected] == [
        "bbox_2d is not four numbers",
        "bbox_2d is not four numbers",
        "coordinate outside 0..1000",
        "degenerate box (x2 <= x1 or y2 <= y1)",
        "no text_content",
        "no text_content",
    ]
    # cut by the token cap: the complete objects are kept, the broken tail is dropped
    cut = '[{"bbox_2d": [0, 0, 500, 500], "text_content": "A"}, {"bbox_2d": [0, 0,'
    assert [line["bbox"] for line in positions.parse_grounding(cut, (200, 100), 1000)[0]] == [
        [0.0, 0.0, 100.0, 50.0]
    ]
    assert positions.parse_grounding("no text here", (10, 10), 1000) == ([], [])


def test_best_match_and_locate_fuzzy() -> None:
    lines = [_boxed_line("Galexco 20", [1, 2, 3, 4]), _boxed_line("QN-3074", [5, 6, 7, 8])]
    assert positions.best_match("QN 3074", lines, 0.6) == {
        "status": "matched",
        "box": [5, 6, 7, 8],
        "score": 1.0,
        "line_text": "QN-3074",
    }
    # 730 vs 30: similarity 2/3, a floor on either side of it
    thirty = [_boxed_line("30", [0, 0, 1, 1])]
    assert positions.best_match("730", thirty, 0.66)["status"] == "matched"
    assert positions.best_match("730", thirty, 0.67) == {
        "status": "unmatched",
        "score": 0.667,
        "line_text": "30",
    }
    tie = [_boxed_line("ab", [0, 0, 1, 1]), _boxed_line("AB!", [2, 2, 3, 3])]
    assert positions.best_match("ab", tie, 0.5)["status"] == "ambiguous"
    assert positions.best_match("30", thirty, 1.0)["status"] == "matched"  # floor is inclusive
    assert positions.best_match("...", lines, 0.1) == {"status": "unmatched", "score": 0.0}
    assert positions.best_match("x", [], 0.1) == {"status": "unmatched", "score": 0.0}
    located = [
        {
            "image_id": "p",
            "readers": {
                "vlm": {"text": "QN 3074", "status": "no_boxes"},
                "paddle": {"text": "zzz", "status": "no_boxes"},
                "surya": {"text": "S", "status": "found", "boxes": [[0, 0, 1, 1]]},
                "other": {"text": "QN 3074", "status": "no_boxes"},
            },
        },
        {"image_id": "q", "readers": {"vlm": {"text": "QN 3074", "status": "no_boxes"}}},
    ]
    run = {"p": {"input_size": [100, 50], "lines": lines}, "q": {"input_size": [1, 1], "lines": []}}
    out = positions.locate_fuzzy(located, {"vlm": ("VLM run", run), "paddle": ("Spot", run)}, 0.6)
    vlm = out[0]["readers"]["vlm"]
    assert (vlm["status"], vlm["boxes"], vlm["input_size"], vlm["label"]) == (
        "matched",
        [[5, 6, 7, 8]],
        [100, 50],
        "VLM run",
    )
    assert vlm["fuzzy"] == {"status": "matched", "score": 1.0, "line_text": "QN-3074"}
    assert out[0]["readers"]["paddle"]["status"] == "no_boxes"
    assert out[0]["readers"]["paddle"]["fuzzy"]["status"] == "unmatched"
    assert out[0]["readers"]["surya"] == located[0]["readers"]["surya"]  # found stays found
    assert "fuzzy" not in out[0]["readers"]["other"]  # no position run for this reader
    assert out[1]["readers"]["vlm"] == located[1]["readers"]["vlm"]  # run has no lines there
    assert located[0]["readers"]["vlm"] == {"text": "QN 3074", "status": "no_boxes"}  # input kept
    # a tie gives no box: the entry stays no_boxes with the ambiguous attempt
    tied = [{"image_id": "t", "readers": {"vlm": {"text": "ab", "status": "no_boxes"}}}]
    (entry,) = positions.locate_fuzzy(
        tied, {"vlm": ("VLM run", {"t": {"input_size": [4, 4], "lines": tie}})}, 0.5
    )
    assert entry["readers"]["vlm"]["status"] == "no_boxes"
    assert "boxes" not in entry["readers"]["vlm"]
    assert entry["readers"]["vlm"]["fuzzy"]["status"] == "ambiguous"


def test_compare_boxes_and_iou() -> None:
    assert positions.iou([0, 0, 10, 10], [5, 0, 15, 10]) == pytest.approx(1 / 3)
    assert positions.iou([0, 0, 1, 1], [2, 2, 3, 3]) == 0.0
    assert positions.iou([0, 0, 0, 0], [0, 0, 0, 0]) == 0.0
    assert positions.centre_distance([0, 0, 10, 10], [5, 0, 15, 10]) == 5.0
    gt = {
        "images": [
            {
                "image_id": "p",
                "lines": [
                    _gt_line("Bernie", "certain", "certain"),
                    _gt_line("Baby", "certain", "uncertain"),
                    _gt_line("Gone", "uncertain", "uncertain"),
                    _gt_line("Only ref", "uncertain", "certain"),
                    _gt_line("Cand", "certain", "certain"),
                    _gt_line("Shift", "certain", "certain"),
                ],
            }
        ]
    }
    reference = {
        "p": {
            "input_size": [100, 50],
            "lines": [
                _boxed_line("Bernie", [10, 10, 30, 20]),
                _boxed_line("Only ref", [0, 0, 5, 5]),
                _boxed_line("Shift", [0, 30, 10, 40]),
                _boxed_line("Gone", [0, 0, 9, 9]),
            ],
        }
    }
    candidate = {
        "p": {
            "input_size": [200, 100],
            "lines": [
                _boxed_line("Bernie", [20, 20, 60, 40]),
                _boxed_line("Cand", [0, 0, 10, 10]),
                _boxed_line("Shift", [10, 60, 20, 80]),
                _boxed_line("Gone", [0, 0, 9, 9]),
            ],
        }
    }
    report = positions.compare_boxes(gt, reference, candidate)
    assert {k: v for k, v in report.items() if k != "pairs"} == {
        "lines_in_both": 2,
        "reference_only": 1,
        "candidate_only": 1,
        "neither": 1,
        "median_iou": 0.75,
        "iou_at_least_0_5": 2,
        "median_centre_distance_diag": 0.0112,
    }
    shift = report["pairs"][1]
    # candidate [10, 60, 20, 80] of 200x100 -> [5, 30, 10, 40] in the 100x50 reference
    assert shift["candidate_box"] == [5.0, 30.0, 10.0, 40.0] and shift["iou"] == 0.5
    assert shift["centre_distance_px"] == 2.5 and shift["centre_distance_diag"] == 0.0224
    assert positions.compare_boxes({"images": []}, {}, {})["median_iou"] is None


def test_positions_cli(tmp_path: Path) -> None:
    raw = tmp_path / "spot.jsonl"
    image = {"kind": "image", "image_id": "p", "input_size": [200, 100], "error": None}
    _jsonl(
        raw,
        {"kind": "header"},
        {**image, "text": "Phở" + _locs(100, 200, 300, 200, 300, 400, 100, 400) + "\nx</s>"},
        {**image, "image_id": "q", "text": None, "error": "Timeout"},
    )
    out = tmp_path / "boxed.jsonl"
    base = ["spotting", "--project-root", str(tmp_path), "--input", str(raw)]
    with pytest.raises(SystemExit) as raised:
        positions.main([*base, "--output", str(out), "--scale", "0"])
    assert raised.value.code == 2
    assert positions.main([*base, "--output", str(out), "--scale", "1000"]) == 0
    header, row, failed = [json.loads(line) for line in out.read_text("utf-8").splitlines()]
    assert header["positions_from"]["sha256"] == common.sha256_file(raw)
    assert header["scale"] == 1000
    assert row["text"] == "Phở" and row["lines"][0]["bbox"] == [20.0, 20.0, 60.0, 40.0]
    assert row["raw_text"].endswith("</s>") and len(row["rejected"]) == 1
    assert failed["error"] == "Timeout" and "lines" not in failed
    with pytest.raises(SystemExit, match="never overwritten"):
        positions.main([*base, "--output", str(out), "--scale", "1000"])
    gt = tmp_path / "gt.json"
    gt.write_text(
        json.dumps(
            {"images": [{"image_id": "p", "lines": [_gt_line("Phở", "certain", "certain")]}]}
        ),
        "utf-8",
    )
    report = tmp_path / "compare.json"
    compare = ["compare", "--project-root", str(tmp_path), "--ground-truth", str(gt)]
    compare += ["--reference", str(out), "--candidate", str(out), "--output", str(report)]
    assert positions.main(compare) == 0
    result = json.loads(report.read_text("utf-8"))
    assert result["lines_in_both"] == 1 and result["median_iou"] == 1.0
    assert result["candidate_sha256"] == common.sha256_file(out)


def test_vlm_grounding_cli_refuses_bad_values(tmp_path: Path) -> None:
    base = ["--profile", "p.yaml", "--project-root", str(tmp_path), "--ground-truth", "g.json"]
    base += ["--image-root", "i", "--output-dir", "o", "--request-timeout", "1"]
    base += ["--gpu-sample-seconds", "1", "--max-long-side", "64"]
    good = {"--prompt": "Spot", "--max-tokens": "8", "--coordinate-scale": "1000"}
    for key, value in (("--prompt", " "), ("--max-tokens", "0"), ("--coordinate-scale", "0")):
        values = {**good, key: value}
        with pytest.raises(SystemExit) as raised:
            grounding.main([*base, *(part for item in values.items() for part in item)])
        assert raised.value.code == 2
    assert not (tmp_path / "o").exists()


# ocr_v3 fixtures: image p has v2 lines Bernie, LOGO (no reader box) and TAG (boxed).
_V3_V2 = {
    "line_fields": "base fields",
    "images": [
        {
            "image_id": "p",
            "lines": [
                _gt_line("Bernie", "certain", "certain"),
                _gt_line("LOGO", "certain", "certain"),
                _gt_line("TAG", "certain", "certain"),
            ],
        },
        {"image_id": "q", "lines": [_gt_line("ONLY", "certain", "certain")]},
    ],
}
_V3_CANDIDATES = [
    _candidate(form, surya=form.upper())
    for form in ("comm", "unsr", "wm1", "wm2", "wm3", "s0l0", "tagg", "l0g0", "pres", "abs")
] + [_candidate("nopos", surya="NOPOS"), _candidate("unans", surya="UNANS")]
_V3_BOXED = {
    "surya": {
        "p": {
            "input_size": [100, 100],
            "lines": [
                _boxed_line("WM1", [0, 0, 10, 10]),
                _boxed_line("WM2", [1, 1, 11, 11]),  # IoU 0.68 with WM1: one cluster
                _boxed_line("WM3", [50, 50, 60, 60]),
                _boxed_line("S0L0", [80, 0, 90, 10]),
                _boxed_line("TAGG", [20, 20, 30, 30]),  # also the box of v2 line TAG
                _boxed_line("L0G0", [40, 0, 50, 10]),
                _boxed_line("COMM", [0, 90, 10, 99]),
            ],
        }
    }
}


def _v3_inputs() -> tuple[dict, dict]:
    confirmation = {
        "schema": review.CONFIRM_SCHEMA,
        "ground_truth_sha256": "g" * 64,
        "review_sha256": "r" * 64,
        "candidates": {
            "p|comm": {"answer": "present", "text": "first glyph only"},
            "p|unsr": {"answer": "unsure", "text": "not sure of the second"},
            "p|wm1": {"answer": "absent", "text": "WM"},
            "p|wm2": {"answer": "absent", "text": " WM "},
            "p|wm3": {"answer": "absent", "text": "WM"},
            "p|s0l0": {"answer": "absent", "text": "SOLO"},
            "p|tagg": {"answer": "absent", "text": "TAG"},
            "p|l0g0": {"answer": "absent", "text": "LOGO"},
            "p|pres": {"answer": "present", "text": ""},
            "p|abs": {"answer": "absent", "text": ""},
            "p|nopos": {"answer": "absent", "text": "NOPOS"},
        },
        "missing_text": {"q": "unread script"},
    }
    true_text = {"use": "true_text_at_box"}
    interpretation = {
        "schema": v3mod.INTERPRETATION_SCHEMA,
        "confirmation_sha256": "c" * 64,
        "overlap_iou": 0.3,
        "candidate_fields": {
            "p|comm": {"use": "comment"},
            "p|unsr": {"use": "comment"},
            **{f"p|{form}": true_text for form in ("wm1", "wm2", "wm3", "s0l0", "tagg", "nopos")},
            "p|l0g0": {**true_text, "same_place_as_v2_line": "LOGO"},
        },
        "missing_text": {"q": {"use": "unread_han_nom_text"}},
    }
    return confirmation, interpretation


_V3_RUNS = {"surya": {"path": "runs/x/b4/surya.jsonl", "sha256": "b" * 64}}


def _build_v3(confirmation: dict, interpretation: dict) -> tuple[dict, dict]:
    return v3mod.build_v3(
        _V3_V2,
        confirmation,
        interpretation,
        _V3_CANDIDATES,
        boxes.locate(_V3_CANDIDATES, _V3_BOXED),
        _V3_BOXED,
        v2_sha256="g" * 64,
        review_sha256="r" * 64,
        confirmation_sha256="c" * 64,
        interpretation_sha256="i" * 64,
        boxed_runs=_V3_RUNS,
    )


def test_build_v3_applies_the_three_field_uses() -> None:
    v3, report = _build_v3(*_v3_inputs())
    added = v3["images"][0]["lines"][3:]
    assert [(line["text"], line["lenient"], line["strict"]) for line in added] == [
        ("COMM", "text_unknown", "text_unknown"),  # comment + present
        ("PRES", "certain", "uncertain"),  # present, no field: reader spelling, lenient only
        ("NOPOS", "certain", "certain"),  # no reader box, no other line of that text
        ("SOLO", "certain", "certain"),
        ("WM", "repeated_pattern", "repeated_pattern"),  # wm1 + wm2 overlap: one line
        ("WM", "repeated_pattern", "repeated_pattern"),
    ]
    assert added[0]["text_unknown"] is True and added[0]["user_comment"] == "first glyph only"
    assert added[2]["position"] is None and added[3]["position"] == [0.8, 0.0, 0.9, 0.1]
    assert added[4]["candidates"] == ["p|wm1", "p|wm2"]
    assert added[4]["position"] == [0.0, 0.0, 0.11, 0.11] and added[4]["repeated_pattern"]
    assert "repeated_pattern" not in added[3]
    assert v3["images"][0]["notes"] == [
        {"candidate": "p|unsr", "answer": "unsure", "user_comment": "not sure of the second"}
    ]
    assert v3["images"][1]["unread_han_nom_text"] is True and len(v3["images"][1]["lines"]) == 1
    assert [(row["text"], row["by"]) for row in report["same_place_as_v2"]] == [
        ("LOGO", "interpretation"),
        ("TAG", "box overlap"),
    ]
    assert [(row["text"], row["lines"]) for row in report["repeated_pattern"]] == [("WM", 2)]
    assert report["not_added"] == [{"candidate": "p|abs", "answer": "absent"}]
    assert report["unanswered"] == [{"candidate": "p|unans", "answer": None}]
    assert v3["schema"] == "r3-a0-ocr-ground-truth-v3" and "c" * 64 in v3["origin"]
    # every input is bound (review F2): interpretation hash and the boxed run identity
    assert f"interpretation sha256 {'i' * 64}" in v3["origin"]
    assert f"surya runs/x/b4/surya.jsonl (sha256 {'b' * 64})" in v3["origin"]
    assert report["inputs"]["interpretation_sha256"] == "i" * 64
    assert report["inputs"]["boxed_runs"] == _V3_RUNS
    assert v3["line_fields"].startswith("base fields; text_unknown")
    assert len(_V3_V2["images"][0]["lines"]) == 3  # v2 untouched
    view = v3mod.with_flagged(v3)
    assert view["schema"] == "r3-a0-ocr-ground-truth-v3-with-flagged"
    assert [line["lenient"] for line in view["images"][0]["lines"][-2:]] == ["certain"] * 2
    assert view["images"][0]["lines"][3]["lenient"] == "text_unknown"  # never scored
    assert common.score_reader(v3, {"p": "WM COMM"}, "lenient")["found"] == 0
    assert [line["text"] for line in view["images"][0]["lines"][-2:]] == ["WM"] * 2
    two_copies = common.score_reader(view, {"p": "WM\nWM"}, "lenient")  # one unit per text
    assert two_copies["found"] == 1 and "WM" not in two_copies["images"][0]["missed"]
    assert common.score_reader(view, {"p": "WM COMM"}, "lenient")["found"] == 1


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda c, i: i["candidate_fields"].pop("p|s0l0"), r"uninterpreted \['p\|s0l0'\]"),
        (
            lambda c, i: i["candidate_fields"].update({"p|abs": {"use": "comment"}}),
            r"interpreted but not typed \['p\|abs'\]",
        ),
        (lambda c, i: i.update(confirmation_sha256="x"), "not written for this confirmation"),
        (lambda c, i: i.update(schema="other"), "is not r3-a0-text-confirm-interpretation-v1"),
        (lambda c, i: i.update(overlap_iou=0), "overlap_iou"),
        (lambda c, i: i.update(overlap_iou=True), "overlap_iou"),
        (lambda c, i: i.update(candidate_fields=[]), "must map keys to objects"),
        (
            lambda c, i: c["candidates"]["p|s0l0"].update(answer="present"),
            "needs the answer absent",
        ),
        (
            lambda c, i: i["candidate_fields"].update({"p|s0l0": {"use": "replace"}}),
            "unknown field use",
        ),
        (
            lambda c, i: i["candidate_fields"]["p|comm"].update(same_place_as_v2_line="x"),
            "true_text_at_box only",
        ),
        (lambda c, i: i.update(missing_text={}), "every missing-text entry"),
        (lambda c, i: i["missing_text"].update({"q": {"use": "x"}}), "unknown missing-text use"),
        (
            lambda c, i: i["candidate_fields"].update({"p|l0g0": {"use": "true_text_at_box"}}),
            "must state same_place_as_v2_line",
        ),
        (lambda c, i: c.update(schema="other"), "is not r3-a0-text-confirm-v1"),
        (lambda c, i: c.update(ground_truth_sha256="x"), "against this ground truth"),
        (lambda c, i: c.update(review_sha256="x"), "against this review"),
        (lambda c, i: c["candidates"].update({"p|zzz": {}}), "not on the page"),
        (lambda c, i: c["candidates"].update({"p|abs": {"answer": "maybe"}}), "unknown answer"),
        (lambda c, i: c["candidates"].update({"p|abs": "absent"}), "must be an object"),
    ],
)
def test_build_v3_refuses_what_the_interpretation_does_not_cover(change, message: str) -> None:
    confirmation, interpretation = _v3_inputs()
    change(confirmation, interpretation)
    with pytest.raises(ValueError, match=message):
        _build_v3(confirmation, interpretation)


def _v3_corrected(forms: tuple[str, ...]) -> tuple[dict, dict]:
    """Decision 372: the user typed ``L0GO`` at these boxes; the true text is the v2 line LOGO,
    whose place is unknown (no reader box), so each box is another copy of it."""

    confirmation, interpretation = _v3_inputs()
    for form in forms:
        confirmation["candidates"][f"p|{form}"]["text"] = "L0GO"
        interpretation["candidate_fields"][f"p|{form}"] = {
            "use": "true_text_at_box",
            "user_text": "L0GO",
            "ground_truth_text": "LOGO",
            "repeats_v2_line": "LOGO",
            "note": "decision 372: copies read LOGO",
        }
    return confirmation, interpretation


def test_build_v3_ground_truth_text_replaces_the_typed_text() -> None:
    v3, report = _build_v3(*_v3_corrected(("wm1", "wm2", "wm3")))
    logo = [line for line in v3["images"][0]["lines"][3:] if line["text"] == "LOGO"]
    assert [(line["candidates"], line["lenient"], line["strict"]) for line in logo] == [
        (["p|wm1", "p|wm2"], "repeated_pattern", "repeated_pattern"),
        (["p|wm3"], "repeated_pattern", "repeated_pattern"),
    ]
    assert all(line["user_text"] == ["L0GO"] for line in logo)
    assert all("decision 368" in line["note"] and "decision 372" in line["note"] for line in logo)
    assert not [line for line in v3["images"][0]["lines"] if line["text"] in ("L0GO", "WM")]
    # l0g0 (same group, stated as the v2 line's place) is still dropped
    assert [(row["candidates"], row["by"]) for row in report["same_place_as_v2"]] == [
        (["p|l0g0"], "interpretation"),
        (["p|tagg"], "box overlap"),
    ]
    # one kept box is still a repeat: the v2 line is another copy
    v3, _ = _build_v3(*_v3_corrected(("wm3",)))
    (single,) = [line for line in v3["images"][0]["lines"][3:] if line["text"] == "LOGO"]
    assert (single["lenient"], single.get("repeated_pattern")) == ("repeated_pattern", True)


def _v3_corrected_field(form: str, **update: object) -> tuple[dict, dict]:
    confirmation, interpretation = _v3_corrected(("wm3",))
    interpretation["candidate_fields"][f"p|{form}"].update(update)
    return confirmation, interpretation


@pytest.mark.parametrize(
    ("inputs", "message"),
    [
        (lambda: _v3_corrected_field("comm", ground_truth_text="X"), "true_text_at_box only"),
        (lambda: _v3_corrected_field("comm", repeats_v2_line="LOGO"), "true_text_at_box only"),
        (lambda: _v3_corrected_field("wm3", user_text="LOGO"), "must repeat the typed text"),
        (lambda: _v3_corrected_field("wm3", ground_truth_text=" "), "non-empty string"),
        (lambda: _v3_corrected_field("wm3", note=""), "needs a note"),
        (lambda: _v3_corrected_field("wm3", repeats_v2_line="TAG"), "is no v2 line equal"),
    ],
)
def test_build_v3_refuses_unbound_corrections(inputs, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        _build_v3(*inputs())


def test_build_v3_refuses_located_rows_of_other_candidates() -> None:
    confirmation, interpretation = _v3_inputs()
    with pytest.raises(ValueError, match="located rows do not match"):
        v3mod.build_v3(
            _V3_V2,
            confirmation,
            interpretation,
            _V3_CANDIDATES,
            boxes.locate(_V3_CANDIDATES[:-1], _V3_BOXED),
            _V3_BOXED,
            v2_sha256="g" * 64,
            review_sha256="r" * 64,
            confirmation_sha256="c" * 64,
            interpretation_sha256="i" * 64,
            boxed_runs=_V3_RUNS,
        )
    with pytest.raises(ValueError, match="boxed_runs must name exactly the boxed readers"):
        v3mod.build_v3(
            _V3_V2,
            confirmation,
            interpretation,
            _V3_CANDIDATES,
            boxes.locate(_V3_CANDIDATES, _V3_BOXED),
            _V3_BOXED,
            v2_sha256="g" * 64,
            review_sha256="r" * 64,
            confirmation_sha256="c" * 64,
            interpretation_sha256="i" * 64,
            boxed_runs={},
        )


def test_tracked_text_confirm_interpretation_covers_the_confirmation() -> None:
    folder = _MAP.parent
    confirmation = json.loads((folder / "text-confirm-v1.json").read_text("utf-8"))
    interpretation = json.loads((folder / "text-confirm-interpretation-v1.json").read_text("utf-8"))
    assert interpretation["confirmation_sha256"] == common.sha256_file(
        folder / "text-confirm-v1.json"
    )
    typed = {k for k, v in confirmation["candidates"].items() if str(v.get("text") or "").strip()}
    assert typed == set(interpretation["candidate_fields"])
    assert set(confirmation["missing_text"]) == set(interpretation["missing_text"])
    corrected = {
        key: (field["user_text"], field["ground_truth_text"])
        for key, field in interpretation["candidate_fields"].items()
        if "ground_truth_text" in field
    }
    assert {key: confirmation["candidates"][key]["text"] for key in corrected} == {
        key: user for key, (user, _) in corrected.items()
    }
    assert set(corrected.values()) == {
        ("GATENCO20", "GATEXCO 20"),
        ("GATENCO", "GATEXCO 20"),
        ("CO20", "CO 20"),
    }
    assert len(corrected) == 11  # 7 GATENCO20 + the lone GATENCO + 3 CO20 (decision 372)
