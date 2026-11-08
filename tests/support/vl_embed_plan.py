"""Explicit CPU example data for evaluation-driver tests; no live language evidence."""

from pathlib import Path

from scripts.retrieval_eval import vl_embed_queries as queries
from scripts.retrieval_eval.vl_embed_plan import EvaluationPlan, load_plan, load_queries

ROOT = Path(__file__).resolve().parents[2]
PLAN = load_plan(ROOT, "configs/evaluation/vl-embed-plan.example.json")
DATA = load_queries(ROOT, PLAN)
QUERIES = {}
for row in DATA:
    if row["block"] == "base":
        tag = "mix:" + row["mix_family"] if row["language"] == "mixed" else row["language"]
        QUERIES.setdefault(row["concept_id"], []).append((tag, row["text"]))
PER_CONCEPT = sum(PLAN.base_shape.values())
CONFIRM = sorted({row["concept_id"] for row in DATA if row["block"] == "extension"})


def changed_plan(**changes):
    return EvaluationPlan.model_validate({**PLAN.model_dump(mode="json"), **changes})


def build_rows():
    return queries.build_rows(DATA)


def validate_rows(rows, labels, forbidden):
    return queries.validate_rows(rows, labels, forbidden, plan=PLAN)
