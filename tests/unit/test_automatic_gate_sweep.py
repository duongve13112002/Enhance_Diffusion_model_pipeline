"""R-074 sweep: an automatic job cannot be put into a human-exit state by any source site.

Requirements: R-070 (no job needs a human), R-074 (every blocking gate has an automatic outcome).
``test_automatic_mode.py`` proves the allowlist table and the behaviour of each exit; this module
proves that the table is the only way out. It reads the source, not the runtime:

* every place that writes a human-exit state (``NEEDS_REVIEW``, ``AWAITING_*``) is either
  unreachable for an automatic job (an early ``return``/``raise`` guard on the frozen mode comes
  first, or the site is the other branch of such a guard) or is named in a table below with the
  reason it is safe, so a new site fails until someone classifies it;
* the only job creator freezes the review mode, so a ``candidate_review_mode`` of ``None`` exists
  only on a row written before the column existed (the store leaves those null on migration);
* every gate id a site names is in ``AUTOMATIC_GATES``, and each gate of R-074 is named by a site.

Legacy (``None``) jobs are human-flow jobs by provenance; their behaviour under an automatic
profile is pinned by ``test_out_of_region_labels.py`` and ``test_user_mask_soft_guide.py``.
"""

from __future__ import annotations

import ast
import re
from collections import Counter
from collections.abc import Iterator
from pathlib import Path

import image_correction
from image_correction.automatic_review import AUTOMATIC_GATES, GateOutcome
from image_correction.correction_jobs import CorrectionJobState

SOURCE_ROOT = Path(image_correction.__file__).resolve().parent

# The store defines the states and their legal transitions; it is not a transition site.
_STORE_MODULE = "correction_jobs.py"

HUMAN_EXIT_STATES = frozenset(
    {
        "AWAITING_PLAN_REVIEW",
        "AWAITING_ROUTE_AUTHORIZATION",
        "AWAITING_CANDIDATE_REVIEW",
        "NEEDS_REVIEW",
    }
)

# (module, function, state) -> (site count, why an automatic job never takes it). The count is
# exact: one more site in the same function fails the test.
_EXCEPTIONS: dict[tuple[str, str, str], tuple[int, str]] = {
    (
        "candidate_coordinator.py",
        "CandidateCoordinator._run_admitted",
        "AWAITING_ROUTE_AUTHORIZATION",
    ): (
        1,
        "automatic rest for the decision-287a re-plan; authorize_automatically mints the grant "
        "(G09 is the terminal when it cannot)",
    ),
    (
        "candidate_coordinator.py",
        "CandidateCoordinator._run_admitted",
        "AWAITING_CANDIDATE_REVIEW",
    ): (
        2,
        "compound guards `automatic_exits and result.relation_envelopes` (G16) and "
        "`automatic_exits and requires_final_count and not gate_counted` (G17) return first; "
        "each site's own condition implies the guard was not taken",
    ),
    ("candidate_coordinator.py", "CandidateCoordinator._run_admitted", "NEEDS_REVIEW"): (
        1,
        "state chosen after `automatic_exits and status is not CANCELLED` returned on every "
        "path, so the NEEDS_REVIEW branch needs an unfrozen job (a CANCELLED result is not a "
        "human state)",
    ),
    ("candidate_coordinator.py", "CandidateCoordinator.review_candidate", "NEEDS_REVIEW"): (
        2,
        "a person's decision on a job already at AWAITING_CANDIDATE_REVIEW, which an automatic "
        "job never reaches",
    ),
    (
        "correction_runtime.py",
        "DurableCorrectionRuntime._await_plan_review",
        "AWAITING_PLAN_REVIEW",
    ): (
        1,
        "G03/G27 PROCEED: the plan-review step of an automatic job; register_automatic_plan "
        "mints the authorization from it",
    ),
}


def _functions(tree: ast.AST) -> Iterator[tuple[str, ast.FunctionDef | ast.AsyncFunctionDef]]:
    def walk(
        node: ast.AST, prefix: str
    ) -> Iterator[tuple[str, ast.FunctionDef | ast.AsyncFunctionDef]]:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ClassDef):
                yield from walk(child, f"{prefix}{child.name}.")
            elif isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef):
                yield f"{prefix}{child.name}", child
                yield from walk(child, f"{prefix}{child.name}.")
            else:
                yield from walk(child, prefix)

    yield from walk(tree, "")


def _with_parents(tree: ast.AST) -> dict[ast.AST, ast.AST]:
    return {child: parent for parent in ast.walk(tree) for child in ast.iter_child_nodes(parent)}


def _is_not_none_check(node: ast.expr) -> bool:
    return (
        isinstance(node, ast.Compare)
        and len(node.ops) == 1
        and isinstance(node.ops[0], ast.IsNot)
        and isinstance(node.comparators[0], ast.Constant)
        and node.comparators[0].value is None
    )


def _is_frozen_automatic(test: ast.expr) -> bool:
    """The frozen-mode test: the `automatic_exits`/`automatic` flag or `candidate_review_mode`."""
    if isinstance(test, ast.Name):
        return test.id in {"automatic_exits", "automatic"}
    if (
        isinstance(test, ast.Compare)
        and len(test.ops) == 1
        and isinstance(test.ops[0], ast.Eq)
        and isinstance(test.left, ast.Attribute)
        and test.left.attr == "candidate_review_mode"
        and isinstance(test.comparators[0], ast.Constant)
        and test.comparators[0].value == "automatic"
    ):
        return True
    if isinstance(test, ast.BoolOp) and isinstance(test.op, ast.And):
        # Only `x is not None` may be conjoined, so the guard still covers every automatic job.
        flags = [item for item in test.values if not _is_not_none_check(item)]
        return len(flags) == 1 and _is_frozen_automatic(flags[0])
    return False


def _always_exits(body: list[ast.stmt]) -> bool:
    last = body[-1]
    if isinstance(last, ast.Return | ast.Raise):
        return True
    return (
        isinstance(last, ast.If)
        and bool(last.orelse)
        and _always_exits(last.body)
        and _always_exits(last.orelse)
    )


def _protected(site: ast.AST, parents: dict[ast.AST, ast.AST], function: ast.AST) -> bool:
    node = site
    while node is not function:
        parent = parents[node]
        if (
            isinstance(parent, ast.If)
            and node in parent.orelse
            and _is_frozen_automatic(parent.test)
        ):
            return True
        if (
            isinstance(parent, ast.If)
            and node in parent.body
            and isinstance(parent.test, ast.UnaryOp)
            and isinstance(parent.test.op, ast.Not)
            and _is_frozen_automatic(parent.test.operand)
        ):
            return True
        for field in ("body", "orelse", "finalbody", "handlers"):
            siblings = getattr(parent, field, None)
            if not isinstance(siblings, list) or node not in siblings:
                continue
            for earlier in siblings[: siblings.index(node)]:
                if (
                    isinstance(earlier, ast.If)
                    and _is_frozen_automatic(earlier.test)
                    and _always_exits(earlier.body)
                ):
                    return True
        node = parent
    return False


def _human_state_name(node: ast.AST) -> str | None:
    if (
        isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Name)
        and node.value.id == "CorrectionJobState"
        and node.attr in HUMAN_EXIT_STATES
    ):
        return node.attr
    return None


def _write_sites() -> tuple[list[tuple[str, str, str, bool]], int]:
    """(module, function, state, protected) for every non-comparison use inside a function."""
    sites: list[tuple[str, str, str, bool]] = []
    scanned = 0
    for path in sorted(SOURCE_ROOT.glob("*.py")):
        if path.name == _STORE_MODULE:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        scanned += 1
        parents = _with_parents(tree)
        for name, function in _functions(tree):
            for node in ast.walk(function):
                state = _human_state_name(node)
                if state is None:
                    continue
                ancestor, in_comparison = parents.get(node), False
                while ancestor is not None and ancestor is not function:
                    if isinstance(ancestor, ast.Compare):
                        in_comparison = True
                        break
                    ancestor = parents.get(ancestor)
                if in_comparison:
                    continue
                # A nested function is visited under its own name only.
                owner = parents[node]
                while not isinstance(owner, ast.FunctionDef | ast.AsyncFunctionDef):
                    owner = parents[owner]
                if owner is not function:
                    continue
                sites.append((path.name, name, state, _protected(node, parents, function)))
    return sites, scanned


def test_human_exit_state_names_match_the_store_enum() -> None:
    pauses = {state.name for state in CorrectionJobState if state.is_review_pause}
    assert pauses | {CorrectionJobState.NEEDS_REVIEW.name} == HUMAN_EXIT_STATES


def test_every_human_exit_write_is_guarded_for_automatic_jobs_or_classified() -> None:
    sites, scanned = _write_sites()
    assert scanned > 100 and sites, "the sweep must read the real source"
    unguarded = Counter(
        (module, function, state) for module, function, state, safe in sites if not safe
    )
    unclassified = {key: count for key, count in unguarded.items() if key not in _EXCEPTIONS}
    assert not unclassified, (
        f"human-exit write without an automatic guard or table entry: {unclassified}"
    )
    drifted = {
        key: (unguarded.get(key, 0), expected)
        for key, (expected, _why) in _EXCEPTIONS.items()
        if unguarded.get(key, 0) != expected
    }
    assert not drifted, f"classified site count changed (found, expected): {drifted}"
    assert all(why for _count, why in _EXCEPTIONS.values())


def test_the_sweep_flags_an_unguarded_site_and_accepts_the_guard_forms() -> None:
    source = (
        "def bad(job):\n"
        "    store.transition(job, CorrectionJobState.NEEDS_REVIEW)\n"
        "def early(job, automatic_exits):\n"
        "    if automatic_exits:\n"
        "        return 1\n"
        "    store.transition(job, CorrectionJobState.NEEDS_REVIEW)\n"
        "def branch(job, automatic_exits):\n"
        "    if automatic_exits:\n"
        "        return 1\n"
        "    else:\n"
        "        store.transition(job, CorrectionJobState.NEEDS_REVIEW)\n"
        "def frozen(current):\n"
        "    if current is not None and current.candidate_review_mode == 'automatic':\n"
        "        return 1\n"
        "    store.transition(current, CorrectionJobState.NEEDS_REVIEW)\n"
        "def falls_through(job, automatic_exits):\n"
        "    if automatic_exits:\n"
        "        log()\n"
        "    store.transition(job, CorrectionJobState.NEEDS_REVIEW)\n"
        "def other_flag(job, other):\n"
        "    if other:\n"
        "        return 1\n"
        "    store.transition(job, CorrectionJobState.NEEDS_REVIEW)\n"
        "def compound(job, automatic_exits, extra):\n"
        "    if automatic_exits and extra:\n"
        "        return 1\n"
        "    store.transition(job, CorrectionJobState.NEEDS_REVIEW)\n"
        "def compared(job):\n"
        "    return job.state in {CorrectionJobState.NEEDS_REVIEW}\n"
    )
    tree = ast.parse(source)
    parents = _with_parents(tree)
    verdicts: dict[str, list[bool]] = {}
    for name, function in _functions(tree):
        for node in ast.walk(function):
            if _human_state_name(node) is None:
                continue
            ancestor = parents.get(node)
            while ancestor is not None and not isinstance(ancestor, ast.Compare):
                ancestor = parents.get(ancestor)
            if ancestor is None:
                verdicts.setdefault(name, []).append(_protected(node, parents, function))
    assert verdicts == {
        "bad": [False],
        "early": [True],
        "branch": [True],
        "frozen": [True],
        "falls_through": [False],
        "other_flag": [False],
        "compound": [False],
    }


def test_the_frozen_flag_is_derived_from_the_job_not_from_the_profile_alone() -> None:
    tree = ast.parse((SOURCE_ROOT / "candidate_coordinator.py").read_text(encoding="utf-8"))
    definitions = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Assign)
        and any(
            isinstance(target, ast.Name) and target.id == "automatic_exits"
            for target in node.targets
        )
    ]
    assert len(definitions) == 1
    text = ast.unparse(definitions[0].value)
    assert "candidate_review_mode" in text and "AUTOMATIC" in text


def test_the_only_job_creator_freezes_the_review_mode() -> None:
    callers: list[tuple[str, ast.Call]] = []
    for path in sorted(SOURCE_ROOT.glob("*.py")):
        if path.name in {_STORE_MODULE, "generation_jobs.py", "store_interfaces.py"}:
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "create_job"
            ):
                callers.append((path.name, node))
    assert [name for name, _call in callers] == ["correction_runtime.py"]
    keywords = {item.arg: item.value for item in callers[0][1].keywords}
    frozen = keywords.get("candidate_review_mode")
    assert frozen is not None
    assert ast.unparse(frozen) == "self._candidates.review_mode.value"


def test_gate_ids_named_in_source_are_in_the_allowlist_and_cover_every_r074_gate() -> None:
    pattern = re.compile(r'(?:"|\')(G\d{2})(?:"|\')')
    named: set[str] = set()
    for path in sorted(SOURCE_ROOT.glob("*.py")):
        if path.name == "automatic_review.py":
            continue
        named |= set(pattern.findall(path.read_text(encoding="utf-8")))
    assert named <= set(AUTOMATIC_GATES), sorted(named - set(AUTOMATIC_GATES))
    # R-074 gate -> the gates that settle it; each must be named by a site and not continue.
    required = {
        "placement": ("G02", "G31"),
        "plural approval": ("G29",),
        "route authorization": ("G09", "G35", "G36"),
        "SAM review": ("G30",),
        "protected evidence": ("G28",),
        "relation envelope": ("G16", "G32"),
        "global evidence": ("G18", "G19", "G20"),
    }
    for label, gates in required.items():
        for gate in gates:
            assert gate in named, f"{label}: {gate} is not raised by any site"
            assert AUTOMATIC_GATES[gate].outcome is not GateOutcome.PROCEED, f"{label}: {gate}"
