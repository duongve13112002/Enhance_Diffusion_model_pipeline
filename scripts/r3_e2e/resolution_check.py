"""Bound PM resolutions for the previous-job S25 gate (decisions 728 and 860, R-261).

A latest generation attempt that sent no reference fails S25 (``references_zero``). When the cause
was an infrastructure failure the job itself recorded (``record.retrieval.failure``, for example a
knowledge-service timeout) and that failure was fixed afterwards, the PM writes a
``pm-resolution.json`` beside the job (``pm_resolution.py``). The gate then lifts only that one
``references_zero`` finding, only when every fact below is positively present and equal.

Invariant (a fail-closed allowlist): the job is a zero-reference job with a recorded integer 0 and
an unrecorded reason (never a skipped retrieval, an unreadable count, ``no_concept_matched`` or
dropped references); its own recorded failure code is listed in the config and equals the
resolution's; the resolution binds the bytes of ``job.json`` and ``terminal.json``, the job id,
case and prompt digest; the fix commit is a full id git resolves to a single-parent commit that is
an ancestor of this checkout's HEAD, changed (added or modified, blob differs) at least one
configured fix path of that failure code, and every such file is committed in HEAD and unmodified in
the working tree; ``job.terminal_at <= committer time <= decided_at <= now + skew``; and the
evidence is a non-empty regular file inside a configured root, outside the job directory, whose
sha256 equals the resolution's. Anything else is a named refusal and the original finding stays.

Decision 860 adds an explicit ``kind: planner_failure``. The bound generation receipt must show
unavailable untrusted-segment retrieval because the model reading was missing, a matching typed
untrusted planner attribution, and integer zero automatic, user and wire sends. Decision 873
adds a Claude HTTP 400 form with its own ``planner_provider_fix_paths``. With both reference
blocks absent, that form also admits a bound failure whose only recorded stage was planning.
Model failures use ``planner_fix_paths``. Both require the commit to predate the gate check.
Decision 882 also accepts an archived-profile-bound change for a Claude planner compiler refusal.
An evaluation timeout requires both its job-owned ambiguous receipt and the same-request 400.
Decision 885 accepts a failed Claude planner reply through the provider fix-commit form. Its
successful, identity-verified call receipt must bind to the deciding attempt before any Git check.
Decision 933 lets a planning abort whose every Claude attempt is a ``response_failure`` of typed
category ``payload_validation`` (a planner payload refusal) use the planner fix paths instead; the
sidecar code is ``claude_payload_validation_failure`` and the same call-receipt checks apply.
Decision 941 (fresh planner attempts) lets those attempts mix ``json_structure`` and
``payload_validation`` refusals in planner order; the deciding attempt picks the code and the call
id (``fresh<n>`` for a fresh call). Any other category stays refused (885 keeps the provider paths).
Decision 886 uses those fix paths for a job-bound Claude keyword-judge reply refusal.
Decision 893 binds a fixed knowledge profile for a zero-reference job whose entire requested
catalogue selection recorded ``pool_unavailable`` (or the service-side deadline ``pool_failed``
with stored detail ``retrieval_timeout``, decision 927) and whose trim and payload show no sends or
drops. The gate rechecks the admitted profile's bytes and validates its non-null concept pool.

Accepted residuals (pending user review; no content parsing is invented for them): a comment-only
edit of a fix path counts as touching it; a later commit may revert the fix (the HEAD id and the
matched paths are reported); the committer date is forgeable by whoever commits; the evidence is
existence-bound (hash, place, regular file) and the PM states that it supports the claim; the
failure code names the failing client family, not the stage (``knowledge_timeout`` is raised by
four clients), so the fix paths are the PM's declaration; ``written_by: pm`` is a self-claim like
``pm-verdict.json``; the job record carries no git revision, so "the job ran without the fix" is
approximated by the time order. Git is only read (no network, no write): a scrubbed allowlist
environment, ``--no-replace-objects``, literal pathspecs, bounded time and output.

What each configured value must protect (checked at load, never by a list of names in source):
``eligible_failures`` codes are compared exactly with the record's ``retrieval.failure`` (records
are never normalised), and a code that folds (case, separators) onto a cause or reason this
tooling names is refused; a code that only resembles one in meaning (``no_concept``) is the PM's
declaration and is reported in ``resolutions_applied``. ``evidence_roots`` are plain project
directories that contain no fix path and are inside none, and an evidence file may not be tracked
by git. ``file_name`` is a plain file name, never a path, alias or Windows device. A fix file marked
``assume-unchanged`` or ``skip-worktree`` is refused (``git status`` would hide an edit of it). A
checkout with an ``info/grafts`` file is refused (git still honours it under
``--no-replace-objects``, measured).
``GIT_CONFIG_GLOBAL`` is honoured from git 2.32; older supported gits see no global file because
``HOME``, ``XDG_*`` and ``APPDATA`` are not inherited. A kill racing the exit of git can signal a
reaped POSIX process group id within a few microseconds (accepted residual; the Windows handle
stays open until the process is reaped).
"""

from __future__ import annotations

import contextlib
import hashlib
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import threading
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, Protocol, get_args

from pydantic import Field, StrictFloat, StrictInt, StrictStr, field_validator, model_validator

from image_correction.audit_provider_clients import READER_CALL_KIND, READER_ROLE
from image_correction.claude_requirement_provider import planner_call_id_prefix
from image_correction.claude_settings import (
    CLAUDE_CALL_ROLES,
    ClaudeCallRole,
    ClaudeSettings,
    resolve_response_format_mode,
)
from image_correction.concept_mentions import (
    MODEL_QUOTE_UNBOUND,
    MODEL_READING_MISSING,
    NO_MENTIONS,
)
from image_correction.concept_selection_schema import POOL_FAILED, POOL_UNAVAILABLE
from image_correction.config import ConfigurationError, load_service_settings
from image_correction.e2e_job_evidence import (
    HASH as HASH,
)
from image_correction.e2e_job_evidence import (
    JOB_FILE,
    KIND_EDIT,
    MIGRATION_FILE,
    PLAN_FILE,
    TERMINAL_FILE,
    EvidenceError,
    PlannedCase,
    bind_receipt,
    planned_case,
)
from image_correction.generation_jobs import GenerationJobState
from image_correction.generation_keyword_evidence import NO_REQUESTABLE_KEYWORDS
from image_correction.generation_references import reference_trim_problem
from image_correction.generation_untrusted_keywords import LEDGER_MODE, TRUSTED_JUDGE_MODE
from image_correction.planner_attribution import LEDGER_CAUSE_TABLE
from image_correction.requirement_ledger import PlannerAttemptKind, PlannerAttemptOutcome
from image_correction.vlm_provider_ids import PROVIDER_CLAUDE

if TYPE_CHECKING:
    from image_correction.config import ResolvedRuntimeSettings

if TYPE_CHECKING or __package__:
    from .list_zero_reference_jobs import (
        CAUSE_NONE_SENT,
        CAUSE_REFERENCES,
        CAUSE_SKIPPED,
        CAUSE_UNRECORDED,
        KNOWN_ZERO_REASONS,
        REASON_UNRECORDED,
        RETRIEVAL_FAILED_PREFIX,
        is_link,
        row_of,
    )
    from .tool_config import (
        REGISTRY_ID,
        StrictModel,
        ToolError,
        project_path,
        read_bounded,
        strict_json,
        strict_yaml_mapping,
    )
else:
    from list_zero_reference_jobs import (
        CAUSE_NONE_SENT,
        CAUSE_REFERENCES,
        CAUSE_SKIPPED,
        CAUSE_UNRECORDED,
        KNOWN_ZERO_REASONS,
        REASON_UNRECORDED,
        RETRIEVAL_FAILED_PREFIX,
        is_link,
        row_of,
    )
    from tool_config import (
        REGISTRY_ID,
        StrictModel,
        ToolError,
        project_path,
        read_bounded,
        strict_json,
        strict_yaml_mapping,
    )

# Protocol-bound: the resolution record schema, its exact key sets and its writer.
RESOLUTION_SCHEMA: Final = "pm-resolution/1"
RESOLVES: Final = "references_zero"
# Protocol-bound: the concept-pool service failure code of a request that hit its service-side
# deadline (a member of ``concept_pool_contracts.POOL_FAILURES``, pinned by a test). Kept here, not
# in ``src``, because ``concept_pool_contracts.py`` is a qualification-bound implementation file.
POOL_RETRIEVAL_TIMEOUT: Final = "retrieval_timeout"
WRITER: Final = "pm"
PLANNER_FAILURE: Final = "planner_failure"
KEYWORD_JUDGE_FAILURE: Final = "keyword_judge_failure"
CONCEPT_POOL_UNAVAILABLE: Final = "concept_pool_unavailable"
RESOLUTION_KEYS: Final = frozenset(
    {
        "schema",
        "resolves",
        "job_id",
        "case_id",
        "original_prompt_sha256",
        "job_record_sha256",
        "terminal_sha256",
        "failure_code",
        "fix_commit",
        "evidence",
        "reason",
        "decided_at",
        "written_by",
    }
)
EVIDENCE_KEYS: Final = frozenset({"path", "sha256"})
FIX_CONFIG_KEYS: Final = frozenset(
    {"path", "key", "old_value", "new_value", "sha256", "archive", "environment_sha256"}
)
# Protocol-bound: plain file names, SHA-256 digests and full SHA-1 commit ids as git prints them.
FILE_NAME: Final = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9_-])?$")
# Safety-bound: Windows opens these names (with any extension) as devices, not files.
DEVICE_NAMES: Final = frozenset(
    {"con", "prn", "aux", "nul", *(f"{kind}{n}" for kind in ("com", "lpt") for n in range(10))}
)
COMMIT: Final = re.compile(r"^[0-9a-f]{40}$")
# Protocol-bound: names of the run's own files a resolution file must not shadow.
RESERVED_FILE_NAMES: Final = frozenset({JOB_FILE, TERMINAL_FILE, PLAN_FILE, MIGRATION_FILE})
DELIVERABLE_PREFIX: Final = "deliverable."
# Safety-bound: characters that make a configured fix path a pathspec, a stream or a Windows alias.
FORBIDDEN_PATH_CHARS: Final = frozenset(':*?[]\\"<>|')
# Safety-bound: the wait for the process-tree kill (a stuck kill must not hang the gate).
KILL_TIMEOUT_SECONDS: Final = 10
# Safety-bound: longest failure code and echoed evidence path.
MAX_CODE_CHARS: Final = 64
MAX_ECHO_CHARS: Final = 300
# Protocol-bound: ``--end-of-options`` and ``--is-shallow-repository`` need this git or newer.
MIN_GIT_VERSION: Final = (2, 24)
# Protocol-bound: the only environment names git inherits (executable lookup on both platforms);
# everything else, including every ``GIT_*`` name, is rebuilt below.
INHERITED_ENV: Final = ("PATH", "PATHEXT", "SystemRoot", "SYSTEMROOT", "WINDIR", "COMSPEC")
GIT_ENV: Final = {
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_TERMINAL_PROMPT": "0",
    "GIT_OPTIONAL_LOCKS": "0",
    "GIT_ASKPASS": "",
    "LC_ALL": "C",
}
GIT_GLOBAL_OPTIONS: Final = (
    "--no-replace-objects",
    "--literal-pathspecs",
    "-c",
    "core.fsmonitor=false",
)
EPOCH: Final = datetime(1970, 1, 1, tzinfo=UTC)

CODE_JOB: Final = "resolution_job_unreadable"
CODE_INVALID: Final = "resolution_invalid"
CODE_MISMATCH: Final = "resolution_binding_mismatch"
CODE_INELIGIBLE: Final = "resolution_not_eligible"
CODE_TERMINAL: Final = "resolution_terminal_unproven"
CODE_TIME: Final = "resolution_time_invalid"
CODE_EVIDENCE: Final = "resolution_evidence_invalid"
CODE_EVIDENCE_MISSING: Final = "resolution_evidence_missing"
CODE_EVIDENCE_HASH: Final = "resolution_evidence_hash_mismatch"
CODE_GIT_UNAVAILABLE: Final = "resolution_git_unavailable"
CODE_GIT_TIMEOUT: Final = "resolution_git_timeout"
CODE_GIT_OUTPUT: Final = "resolution_git_output_too_large"
CODE_GIT_FAILED: Final = "resolution_git_failed"
CODE_GIT_OLD: Final = "resolution_git_too_old"
CODE_GIT_TOPLEVEL: Final = "resolution_git_wrong_toplevel"
CODE_GIT_SHALLOW: Final = "resolution_git_shallow_repository"
CODE_GIT_GRAFTS: Final = "resolution_git_grafts_present"
CODE_COMMIT_UNKNOWN: Final = "resolution_fix_commit_unknown"
CODE_COMMIT_ANCESTRY: Final = "resolution_fix_commit_not_an_ancestor"
CODE_COMMIT_PARENTS: Final = "resolution_fix_commit_not_single_parent"
CODE_FIX_PATH: Final = "resolution_fix_path_untouched"
CODE_WORKTREE: Final = "resolution_fix_not_in_working_tree"
CODE_INTERNAL: Final = "resolution_internal_error"
CODE_CONFIG: Final = "resolution_config_fix_invalid"

# Protocol-bound: the planner attribution reason and the SDK class/status the receipt serializes.
CLAUDE_PROVIDER_FAILURE: Final = "claude_provider_failure"
CLAUDE_RESPONSE_FAILURE: Final = "claude_response_failure"
# Decision 933: the sidecar code of a refused planner payload, kept apart from 885's reply-form
# code so each is lifted only by its own configured fix paths.
CLAUDE_PAYLOAD_FAILURE: Final = "claude_payload_validation_failure"
CLAUDE_REPLY_CODES: Final = (CLAUDE_RESPONSE_FAILURE, CLAUDE_PAYLOAD_FAILURE)
# Protocol-bound: the typed planner-attempt category of a reply that parsed but failed the payload.
PAYLOAD_VALIDATION_CATEGORY: Final = "payload_validation"
JSON_STRUCTURE_CATEGORY: Final = "json_structure"
CLAUDE_REPLY_CATEGORIES: Final = (JSON_STRUCTURE_CATEGORY, PAYLOAD_VALIDATION_CATEGORY)
# Protocol-bound: the generation judge's outer code for the reader's local reply refusal.
KEYWORD_JUDGE_RESPONSE_FAILURE: Final = "vlm_response_validation_failed"
# Protocol-bound: ClaudeAuditClient encodes the owning job hash prefix and a UUID hex suffix.
CLAUDE_READER_CALL_ID: Final = re.compile(
    rf"audit-{PROVIDER_CLAUDE}:([0-9a-f]{{32}}):"
    rf"{READER_CALL_KIND.replace('_', '-')}-[0-9a-f]{{32}}"
)
CLAUDE_BAD_REQUEST_DETAIL: Final = "BadRequestError:400"
CLAUDE_DEADLINE_EXCEEDED: Final = "claude_deadline_exceeded"
CLAUDE_FORMAT_KEY: Final = "claude.response_format_mode"
CLAUDE_SCHEMA_MODE: Final = "json_schema"
# The role whose reply format decision 882 changes (the planner's schema compile refusal).
PLANNER_ROLE: Final[ClaudeCallRole] = "planner"
CLAUDE_FORMAT_MODES: Final = frozenset(
    get_args(ClaudeSettings.model_fields["response_format_mode"].annotation)
)
CLAUDE_COMPILER_ERROR: Final = "Schema is too complex."
CLAUDE_REQUEST_ID: Final = re.compile(r"req_[A-Za-z0-9_-]{1,128}")
PLANNER_IDENTITY_MISSING: Final = "planner_identity_missing"
ENVIRONMENT_FILE: Final = "environment.json"


class ResolutionRefusal(Exception):  # noqa: N818 - a refusal result with a closed code
    """A named refusal; ``detail`` holds closed values only, never record text."""

    def __init__(self, code: str, **detail: Any) -> None:
        super().__init__(code)
        self.code = code
        self.detail = detail


def _valid_failure_code(code: str) -> bool:
    return (
        0 < len(code) <= MAX_CODE_CHARS
        and code == code.strip()
        and code.isascii()
        and code.isprintable()
    )


def _fold(text: str) -> str:
    """Case and separator folding used to compare a configured code with the names we know."""

    return "".join(char for char in text.casefold() if char.isalnum())


def is_plain_file_name(value: str) -> bool:
    """A single file name: no path, trailing dot, alias or Windows device name."""

    return (
        FILE_NAME.fullmatch(value) is not None
        and value.split(".", 1)[0].casefold() not in DEVICE_NAMES
    )


def valid_fix_path(text: str, min_depth: int) -> bool:
    """A project-relative POSIX file or directory with enough depth and no pathspec syntax."""

    return plain_relative(text, min_depth)


def plain_relative(text: str, min_depth: int) -> bool:
    """A project-relative POSIX path of plain components (no ``.``, ``..``, pathspec or alias)."""

    parts = text.split("/")
    return (
        len(parts) >= min_depth
        and not text.startswith("-")
        and not any(char in FORBIDDEN_PATH_CHARS or ord(char) < 32 for char in text)
        and all(
            part not in {"", ".", ".."}
            and not part.endswith((".", " "))
            and part.casefold() != ".git"
            for part in parts
        )
    )


class PmResolutionConfig(StrictModel):
    """Deployment choices of the resolution exception; every field is required."""

    file_name: StrictStr = Field(pattern=FILE_NAME.pattern)
    # Failure code the job records (``retrieval.failure``) -> the project files a fix must change.
    eligible_failures: dict[StrictStr, tuple[StrictStr, ...]] = Field(min_length=1)
    planner_fix_paths: tuple[StrictStr, ...] = Field(min_length=1)
    planner_provider_fix_paths: tuple[StrictStr, ...] = Field(min_length=1)
    planner_provider_config_fixes: dict[StrictStr, tuple[StrictStr, ...]] = Field(min_length=1)
    knowledge_profile_roots: tuple[StrictStr, ...] = Field(min_length=1)
    # Fewest path components a fix path needs, so a top-level file or a package directory cannot
    # make nearly any later commit qualify. A deployment choice (S23): the PM sets it.
    min_fix_path_depth: StrictInt = Field(ge=1)
    evidence_roots: tuple[StrictStr, ...] = Field(min_length=1)
    max_evidence_bytes: StrictInt = Field(ge=1)
    # Argument prefix that starts git (``["git"]``); an entry never starts with ``-``.
    git_command: tuple[StrictStr, ...] = Field(min_length=1)
    # ``threading.TIMEOUT_MAX`` is the platform's own bound: above it the timer thread raises and
    # no timeout would be enforced. Any lower ceiling is the deployment's choice (S23).
    git_timeout_seconds: StrictInt | StrictFloat = Field(gt=0, le=threading.TIMEOUT_MAX)
    max_git_output_bytes: StrictInt = Field(ge=1)
    # Tolerated clock difference between the host that wrote ``decided_at`` and this one.
    max_future_skew_seconds: StrictInt = Field(ge=0)

    @field_validator("file_name")
    @classmethod
    def _not_a_run_file(cls, value: str) -> str:
        folded = value.casefold()
        if folded in RESERVED_FILE_NAMES or folded.startswith(DELIVERABLE_PREFIX):
            raise ValueError("file_name must not be a job record or deliverable name")
        if not is_plain_file_name(value):
            raise ValueError("file_name must be a plain file name")
        return value

    @field_validator("eligible_failures")
    @classmethod
    def _eligible(cls, value: dict[str, tuple[str, ...]]) -> dict[str, tuple[str, ...]]:
        # Never a cause or reason this tooling already names: those have their own allowlists.
        named = {
            *KNOWN_ZERO_REASONS,
            REASON_UNRECORDED,
            CAUSE_NONE_SENT,
            CAUSE_REFERENCES,
            CAUSE_SKIPPED,
            CAUSE_UNRECORDED,
        }
        known = {_fold(name) for name in named}
        for code, paths in value.items():
            # Records are never normalised (the match is exact), so this fold only refuses a
            # configured spelling of a cause or reason name; it is not a second matcher.
            if not _valid_failure_code(code) or code in named or _fold(code) in known:
                raise ValueError("eligible_failures needs plain failure codes, not cause names")
            if not paths or len(set(paths)) != len(paths):
                raise ValueError("fix_paths needs distinct project-relative files")
        return value

    @field_validator("evidence_roots", "knowledge_profile_roots")
    @classmethod
    def _roots(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len({item.casefold() for item in value}) != len(value) or not all(
            plain_relative(item, 1) for item in value
        ):
            raise ValueError("needs distinct, plain project-relative directories")
        return value

    @field_validator("planner_fix_paths", "planner_provider_fix_paths")
    @classmethod
    def _distinct_planner_paths(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len({path.casefold() for path in value}) != len(value):
            raise ValueError("fix_paths needs distinct project-relative files")
        return value

    @field_validator("planner_provider_config_fixes")
    @classmethod
    def _config_fixes(cls, value: dict[str, tuple[str, ...]]) -> dict[str, tuple[str, ...]]:
        if set(value) != {CLAUDE_FORMAT_KEY}:
            raise ValueError("planner_provider_config_fixes requires the supported profile key")
        targets = value[CLAUDE_FORMAT_KEY]
        if (
            not targets
            or len(set(targets)) != len(targets)
            or not set(targets) <= CLAUDE_FORMAT_MODES
        ):
            raise ValueError("planner_provider_config_fixes needs distinct supported target values")
        return value

    @model_validator(mode="after")
    def _roots_hold_no_fix_path(self) -> PmResolutionConfig:
        depth = self.min_fix_path_depth
        paths = [*self.planner_fix_paths, *self.planner_provider_fix_paths]
        paths.extend(path for paths in self.eligible_failures.values() for path in paths)
        if not all(valid_fix_path(path, depth) for path in paths):
            raise ValueError("fix_paths needs plain project-relative files of enough depth")
        # Evidence is a measurement: a root that contains (or sits inside) a fix path would make
        # the fixed source itself valid evidence.
        fixes = [path.casefold() for path in paths]
        for root in (item.casefold() for item in self.evidence_roots):
            if any(
                fix == root or fix.startswith(root + "/") or root.startswith(fix + "/")
                for fix in fixes
            ):
                raise ValueError("an evidence root must not contain or sit inside a fix path")
        return self

    @field_validator("git_command")
    @classmethod
    def _command(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if any(not item.strip() or item.startswith("-") or "\x00" in item for item in value):
            raise ValueError("git_command entries must be non-empty and not start with '-'")
        return value


def instant_seconds(value: object) -> float | None:
    """Seconds since the epoch of a timezone-aware ISO stamp, else ``None`` (never raises)."""

    if not isinstance(value, str) or not value or len(value) > MAX_CODE_CHARS:
        return None
    try:
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            return None
        return (parsed - EPOCH).total_seconds()
    except (ValueError, OverflowError, OSError):
        return None


# git (read-only)


@dataclass(frozen=True, slots=True)
class FixFacts:
    """What git proved about one fix commit."""

    head: str
    committer_seconds: int
    matched_paths: tuple[str, ...]


class FixSource(Protocol):
    def fix_facts(self, commit: str, fix_paths: Sequence[str]) -> FixFacts: ...

    def is_tracked(self, path: str) -> bool: ...


def _git_env() -> dict[str, str]:
    env = {name: os.environ[name] for name in INHERITED_ENV if name in os.environ}
    env.update(GIT_ENV)
    env["GIT_CONFIG_GLOBAL"] = os.devnull  # honoured from git 2.32; see the module docstring
    return env


def _expire(process: subprocess.Popen[bytes], timed_out: threading.Event) -> None:
    """The timer's action: stop git only while it still runs (it may have just exited)."""

    if process.poll() is not None:
        return
    timed_out.set()
    _kill_tree(process)


def _kill_tree(process: subprocess.Popen[bytes]) -> None:
    """Stop the process this module started and its children (a wrapper may spawn the real git)."""

    try:
        if sys.platform == "win32":
            taskkill = os.path.join(os.environ.get("SYSTEMROOT", ""), "System32", "taskkill.exe")
            if os.path.isfile(taskkill):
                subprocess.run(
                    [taskkill, "/F", "/T", "/PID", str(process.pid)],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=KILL_TIMEOUT_SECONDS,
                    check=False,
                    creationflags=subprocess.CREATE_NO_WINDOW,  # decision 756 (Windows branch)
                )
        else:
            os.killpg(process.pid, signal.SIGKILL)
    except (OSError, subprocess.SubprocessError):
        pass
    with contextlib.suppress(OSError):
        process.kill()


class Git:
    """Read-only git behind one checkout; every call is bounded in time and output."""

    def __init__(self, config: PmResolutionConfig, root: Path) -> None:
        self._config = config
        self._root = root.resolve()
        self._executable: str | None = None
        self._head: str | None = None

    def _resolve_executable(self) -> str:
        name = self._config.git_command[0]
        if os.path.isabs(name):
            found: str | None = name if os.path.isfile(name) else None
        elif os.sep in name or "/" in name:
            found = None  # a relative path would depend on the working directory
        else:
            directories = [d for d in os.environ.get("PATH", "").split(os.pathsep) if d]
            absolute = [d for d in directories if os.path.isabs(d)]
            found = shutil.which(name, path=os.pathsep.join(absolute))
            if found is not None:
                parent = os.path.normcase(os.path.dirname(found))
                if not os.path.isabs(found) or parent not in {
                    os.path.normcase(d) for d in absolute
                }:
                    found = None
        if found is None:
            raise ResolutionRefusal(CODE_GIT_UNAVAILABLE)
        return found

    def _run(
        self, *args: str, scoped: bool = True, ok: tuple[int, ...] = (0,)
    ) -> tuple[int, bytes]:
        if self._executable is None:
            self._executable = self._resolve_executable()
        scope = ("-C", str(self._root)) if scoped else ()
        argv = [
            self._executable,
            *self._config.git_command[1:],
            *GIT_GLOBAL_OPTIONS,
            *scope,
            *args,
        ]
        cap = self._config.max_git_output_bytes
        try:
            process = subprocess.Popen(
                argv,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                env=_git_env(),
                cwd=str(self._root),
                # POSIX: own process group, so the whole tree can be stopped (Windows: taskkill /T).
                start_new_session=sys.platform != "win32",
                creationflags=getattr(
                    subprocess, "CREATE_NO_WINDOW", 0
                ),  # decision 756; 0 off Windows
            )
        except OSError as error:
            raise ResolutionRefusal(CODE_GIT_UNAVAILABLE, error=type(error).__name__) from error
        timed_out = threading.Event()

        timer = threading.Timer(
            float(self._config.git_timeout_seconds), _expire, args=(process, timed_out)
        )
        timer.start()
        try:
            assert process.stdout is not None
            data = process.stdout.read(cap + 1)
            if len(data) > cap:
                _kill_tree(process)
                raise ResolutionRefusal(CODE_GIT_OUTPUT)
            code = process.wait()
        finally:
            timer.cancel()
            if process.poll() is None:
                _kill_tree(process)
            process.wait()
            if process.stdout is not None:
                process.stdout.close()
        if timed_out.is_set():
            raise ResolutionRefusal(CODE_GIT_TIMEOUT)
        if code not in ok:
            raise ResolutionRefusal(CODE_GIT_FAILED, exit_code=code)
        return code, data

    def _text(self, *args: str) -> str:
        _, data = self._run(*args)
        try:
            return data.decode("utf-8")
        except UnicodeDecodeError as error:
            raise ResolutionRefusal(CODE_GIT_FAILED, error="not_utf8") from error

    def head(self) -> str:
        """Check the checkout once (version, toplevel, history) and return the HEAD commit id."""

        if self._head is not None:
            return self._head
        match = re.match(r"^git version (\d+)\.(\d+)", self._text("--version").strip())
        # ``--version`` is no repository command, but the scope options are harmless for it.
        if match is None:
            raise ResolutionRefusal(CODE_GIT_FAILED, error="version_unreadable")
        if (int(match.group(1)), int(match.group(2))) < MIN_GIT_VERSION:
            raise ResolutionRefusal(CODE_GIT_OLD)
        top = self._text("rev-parse", "--show-toplevel").rstrip("\r\n")
        try:
            same = os.path.normcase(str(Path(top).resolve())) == os.path.normcase(str(self._root))
        except OSError:
            same = False
        if not same:
            raise ResolutionRefusal(CODE_GIT_TOPLEVEL)
        if self._text("rev-parse", "--is-shallow-repository").strip() != "false":
            raise ResolutionRefusal(CODE_GIT_SHALLOW)
        # Measured (docs/note: gate728 fix round): ``--no-replace-objects`` does NOT switch the
        # legacy ``info/grafts`` file off, and a graft rewrites the parents ancestry rests on.
        grafts = self._text("rev-parse", "--git-path", "info/grafts").strip()
        if grafts and (self._root / grafts).exists():
            raise ResolutionRefusal(CODE_GIT_GRAFTS)
        head = self._text("rev-parse", "--verify", "--end-of-options", "HEAD^{commit}").strip()
        if COMMIT.fullmatch(head) is None:
            raise ResolutionRefusal(CODE_GIT_FAILED, error="head_unreadable")
        self._head = head
        return head

    def fix_facts(self, commit: str, fix_paths: Sequence[str]) -> FixFacts:
        head = self.head()
        _, resolved = self._run(
            "rev-parse", "--verify", "--end-of-options", f"{commit}^{{commit}}", ok=(0, 1, 128)
        )
        if resolved.decode("utf-8", "replace").strip() != commit:
            # Unknown ids, tags, trees and refs named like an id all fail the printed-id check.
            raise ResolutionRefusal(CODE_COMMIT_UNKNOWN)
        lines = self._text("show", "-s", "--format=%H%n%P%n%ct", "--end-of-options", commit).split(
            "\n"
        )
        if len(lines) < 3 or lines[0] != commit:
            raise ResolutionRefusal(CODE_GIT_FAILED, error="commit_unreadable")
        parents = lines[1].split()
        if len(parents) != 1 or COMMIT.fullmatch(parents[0]) is None:
            raise ResolutionRefusal(CODE_COMMIT_PARENTS)
        if not re.fullmatch(r"[0-9]{1,15}", lines[2]):
            raise ResolutionRefusal(CODE_GIT_FAILED, error="commit_time_unreadable")
        committed = int(lines[2])
        code, _ = self._run("merge-base", "--is-ancestor", commit, head, ok=(0, 1))
        if code != 0:
            raise ResolutionRefusal(CODE_COMMIT_ANCESTRY)
        matched = self._matched(parents[0], commit, fix_paths)
        if not matched:
            raise ResolutionRefusal(CODE_FIX_PATH)
        self._committed_and_clean(head, matched)
        return FixFacts(head=head, committer_seconds=committed, matched_paths=matched)

    def _matched(self, parent: str, commit: str, fix_paths: Sequence[str]) -> tuple[str, ...]:
        _, raw = self._run(
            "diff-tree", "-r", "--raw", "-z", "--no-renames", "--no-commit-id", parent, commit
        )
        tokens = raw.split(b"\x00")
        if tokens and tokens[-1] == b"":
            tokens.pop()
        if len(tokens) % 2:
            raise ResolutionRefusal(CODE_GIT_FAILED, error="diff_unreadable")
        matched: set[str] = set()
        for meta, name in zip(tokens[0::2], tokens[1::2], strict=True):
            fields = meta.decode("ascii", "replace").lstrip(":").split(" ")
            if len(fields) != 5:
                raise ResolutionRefusal(CODE_GIT_FAILED, error="diff_unreadable")
            _, _, old_blob, new_blob, status = fields
            # Added or modified with a different blob: a deletion, a type change and a mode-only
            # change are no fix of the failing code path.
            if status not in {"A", "M"} or old_blob == new_blob:
                continue
            try:
                path = name.decode("utf-8")
            except UnicodeDecodeError as error:
                raise ResolutionRefusal(CODE_GIT_FAILED, error="path_not_utf8") from error
            if any(path == item or path.startswith(item + "/") for item in fix_paths):
                matched.add(path)
        return tuple(sorted(matched))

    def _committed_and_clean(self, head: str, files: tuple[str, ...]) -> None:
        _, listed = self._run("ls-tree", "-r", "-z", "--name-only", head, "--", *files)
        present = {item.decode("utf-8", "replace") for item in listed.split(b"\x00") if item}
        # ``git status`` trusts the index: an assume-unchanged or skip-worktree flag hides an edit.
        # ``ls-files -v`` tags a normal entry ``H``; ``h``/``S``/``s``/``M`` are refused.
        _, tagged = self._run("ls-files", "-v", "-z", "--cached", "--", *files)
        entries = [item.decode("utf-8", "replace") for item in tagged.split(b"\x00") if item]
        if {item[2:] for item in entries} != set(files) or any(
            not item.startswith("H ") for item in entries
        ):
            raise ResolutionRefusal(CODE_WORKTREE, error="index_flag_or_entry")
        _, status = self._run(
            "status", "--porcelain=v1", "-z", "--untracked-files=no", "--ignore-submodules=all",
            "--", *files,
        )  # fmt: skip
        if present != set(files) or status.strip(b"\x00"):
            raise ResolutionRefusal(CODE_WORKTREE)

    def is_tracked(self, path: str) -> bool:
        """Whether the checkout's index holds this file (evidence must not be a tracked file)."""

        self.head()  # version, toplevel, shallow and grafts are checked before any other call
        _, listed = self._run("ls-files", "-z", "--cached", "--", path)
        return bool(listed.strip(b"\x00"))


# the job and the resolution


@dataclass(frozen=True, slots=True)
class ClaudeConfigFailure:
    code: str
    call_id: str
    needs_diagnostic: bool


@dataclass(frozen=True, slots=True)
class ClaudeReplyFailure:
    call_id: str
    model_id: str
    response_sha256: str
    payload_validation: bool = False


@dataclass(frozen=True, slots=True)
class JobBytes:
    """The job facts a resolution binds, from one read of each record."""

    job_sha256: str
    terminal_sha256: str
    job_id: str
    case_id: str
    prompt_sha256: str
    failure: object
    created_at: object
    terminal_at: object
    row: Mapping[str, Any]
    planner_failure: str | None
    config_sha256: object
    claude_config_failure: ClaudeConfigFailure | None
    claude_reply_failure: ClaudeReplyFailure | None = None
    claude_keyword_judge_failed: bool = False
    concept_pool_unavailable: bool = False


def require_regular_file(path: Path, code: str) -> None:
    try:
        if is_link(path) or not stat.S_ISREG(path.lstat().st_mode):
            raise ResolutionRefusal(code, file=path.name, error="not_a_regular_file")
    except OSError as error:
        raise ResolutionRefusal(code, file=path.name, error=type(error).__name__) from error


def _regular_bytes(path: Path, limit: int, code: str) -> bytes:
    require_regular_file(path, code)
    try:
        return read_bounded(path, limit)
    except (OSError, ToolError) as error:
        raise ResolutionRefusal(code, file=path.name, error=type(error).__name__) from error


def _object(data: bytes, name: str, code: str) -> dict[str, Any]:
    try:
        document = strict_json(data)
    except (ValueError, UnicodeError) as error:
        raise ResolutionRefusal(code, file=name, error=type(error).__name__) from error
    if not isinstance(document, dict):
        raise ResolutionRefusal(code, file=name, error="not_an_object")
    return document


@dataclass(frozen=True, slots=True)
class BoundReceipt:
    job: Mapping[str, Any]
    terminal: Mapping[str, Any]
    job_sha256: str
    terminal_sha256: str
    job_id: str
    planned: PlannedCase


def regular_object(path: Path, limit: int, code: str) -> dict[str, Any]:
    return _object(_regular_bytes(path, limit, code), path.name, code)


def read_bound_receipt(
    job_dir: Path,
    limit: int,
    *,
    job_file: str = JOB_FILE,
    terminal_file: str = TERMINAL_FILE,
    project_root: Path | None = None,
) -> BoundReceipt:
    job_bytes = _regular_bytes(job_dir / job_file, limit, CODE_JOB)
    terminal_bytes = _regular_bytes(job_dir / terminal_file, limit, CODE_JOB)
    job = _object(job_bytes, job_file, CODE_JOB)
    terminal = _object(terminal_bytes, terminal_file, CODE_JOB)
    try:
        plan = regular_object(job_dir.parent / PLAN_FILE, limit, CODE_JOB)
        planned = planned_case(plan, job_dir.name, project_root=project_root)
        job_id = bind_receipt(job_dir, job, terminal, planned)
    except EvidenceError as error:
        if error.field is not None:
            raise ResolutionRefusal(CODE_MISMATCH, fields=[error.field]) from error
        raise ResolutionRefusal(CODE_JOB, file=error.file, error=str(error)) from error
    return BoundReceipt(
        job,
        terminal,
        hashlib.sha256(job_bytes).hexdigest(),
        hashlib.sha256(terminal_bytes).hexdigest(),
        job_id,
        planned,
    )


def _untrusted_planner_attribution(evidence: Mapping[str, Any]) -> Mapping[str, Any] | None:
    attribution = evidence.get("attribution")
    if (
        evidence.get("trusted") is not False
        or not isinstance(attribution, Mapping)
        or "standing_ledger" not in attribution
        or attribution["standing_ledger"] is not None
    ):
        return None
    return attribution


def _deciding_claude_attempt(
    evidence: Mapping[str, Any], attribution: Mapping[str, Any]
) -> Mapping[str, Any] | None:
    attempts = evidence.get("attempts")
    index = attribution.get("deciding_attempt")
    if (
        attribution.get("untrusted_cause") != "prompt_or_system"
        or not isinstance(attempts, list)
        or not attempts
        or type(index) is not int
        or index != len(attempts) - 1
        or attribution.get("deciding_provider") != PROVIDER_CLAUDE
    ):
        return None
    attempt = attempts[index]
    if (
        not isinstance(attempt, Mapping)
        or type(attempt.get("index")) is not int
        or attempt["index"] != index
        or attempt.get("provider_id") != PROVIDER_CLAUDE
    ):
        return None
    return attempt


def _claude_planner_bad_request(
    evidence: Mapping[str, Any], attribution: Mapping[str, Any]
) -> bool:
    attempt = _deciding_claude_attempt(evidence, attribution)
    return (
        attribution.get("untrusted_reason") == CLAUDE_PROVIDER_FAILURE
        and attempt is not None
        and attempt.get("outcome") == PlannerAttemptOutcome.PROVIDER_FAILURE.value
        and attempt.get("provider_failure_detail") == CLAUDE_BAD_REQUEST_DETAIL
    )


def _planner_failure_code(record: Mapping[str, Any], retrieval: Mapping[str, Any]) -> str | None:
    """Read the planner refusal and zero-send proof from the generation receipt."""

    evidence = record.get("planner_evidence")
    payload = record.get("reference_payload")
    if (
        "failure" in retrieval
        or not isinstance(evidence, Mapping)
        or not isinstance(payload, Mapping)
    ):
        return None
    attribution = _untrusted_planner_attribution(evidence)
    if attribution is None or attribution != record.get("planner_attribution"):
        return None
    counts = [payload.get(key) for key in ("sent", "user_sent", "wire_sent")]
    if "references" in retrieval:
        counts.append(retrieval["references"])
    if not all(type(count) is int and count == 0 for count in counts):
        return None
    code = attribution.get("untrusted_reason")
    cause = attribution.get("untrusted_cause")
    if not isinstance(code, str) or LEDGER_CAUSE_TABLE.get(code) != cause:
        return None
    if cause == "model":
        return code
    if _claude_planner_bad_request(evidence, attribution):
        return code
    return None


def _planning_abort_evidence(receipt: BoundReceipt) -> Mapping[str, Any] | None:
    """A failed planning call precedes all reference sends in the generation pipeline."""

    record = receipt.job["record"]
    timeline = record.get("timeline")
    if (
        "retrieval" in record
        or "reference_payload" in record
        or receipt.terminal.get("state") != GenerationJobState.FAILED.value
        or not isinstance(timeline, list)
        or len(timeline) != 1
        or not isinstance(timeline[0], Mapping)
        or timeline[0].get("stage") != "planning"
    ):
        return None
    evidence = record.get("failure_evidence")
    return evidence if isinstance(evidence, Mapping) else None


def _claude_config_failure(
    evidence: Mapping[str, Any] | None, job_id: str, planner_failure: str | None
) -> ClaudeConfigFailure | None:
    if evidence is None:
        return None
    attribution = _untrusted_planner_attribution(evidence)
    if attribution is None:
        return None
    attempt = _deciding_claude_attempt(evidence, attribution)
    if attempt is None or (call_id := _claude_attempt_call_id(job_id, evidence, attempt)) is None:
        return None
    if planner_failure == CLAUDE_PROVIDER_FAILURE:
        return ClaudeConfigFailure(CLAUDE_PROVIDER_FAILURE, call_id, False)
    if (
        attribution.get("untrusted_reason") == CLAUDE_DEADLINE_EXCEEDED
        and attempt.get("outcome") == PlannerAttemptOutcome.DEADLINE_EXCEEDED.value
        and attempt.get("provider_failure_detail") == "TimeoutError"
    ):
        return ClaudeConfigFailure(CLAUDE_DEADLINE_EXCEEDED, call_id, True)
    return None


def _claude_attempt_call_id(
    job_id: str, evidence: Mapping[str, Any], attempt: Mapping[str, Any]
) -> str | None:
    """The ledger call id of one recorded attempt, as the Claude provider names it.

    A fresh call is named ``fresh<n>`` (``n`` counts the fresh calls of the job up to and
    including it), so its name depends on the attempts that came before it.
    """

    kind = attempt.get("attempt")
    if not isinstance(kind, str) or kind not in (
        PlannerAttemptKind.NORMAL.value,
        PlannerAttemptKind.REPAIR.value,
        PlannerAttemptKind.FALLBACK.value,
        PlannerAttemptKind.FRESH.value,
    ):
        return None
    if kind != PlannerAttemptKind.FRESH.value:
        return planner_call_id_prefix(job_id) + kind
    attempts = evidence.get("attempts")
    position = attempt.get("index")
    if (
        not isinstance(attempts, list)
        or type(position) is not int
        or not 0 <= position < len(attempts)
        or attempts[position] is not attempt
    ):
        return None
    earlier = sum(
        isinstance(item, Mapping) and item.get("attempt") == PlannerAttemptKind.FRESH.value
        for item in attempts[:position]
    )
    return f"{planner_call_id_prefix(job_id)}{kind}{earlier + 1}"


def _claude_reply_failure(
    evidence: Mapping[str, Any], attribution: Mapping[str, Any], job_id: str
) -> ClaudeReplyFailure | None:
    if attribution.get("untrusted_reason") != CLAUDE_RESPONSE_FAILURE:
        return None
    attempt = _deciding_claude_attempt(evidence, attribution)
    if (
        attempt is None
        or attempt.get("outcome") != PlannerAttemptOutcome.RESPONSE_FAILURE.value
        or attempt.get("provider_failure_detail") is not None
    ):
        return None
    category = attempt.get("schema_error_category")
    payload = type(category) is str and category == PAYLOAD_VALIDATION_CATEGORY
    # Decision 933: a refused payload counts only when every attempt of the job is a model reply
    # refusal. Decision 941: a fresh call may follow an unreadable first reply, so those attempts
    # may mix the two refusal categories; the deciding attempt then names the failure.
    if payload:
        if not _all_claude_reply_refusals(evidence):
            return None
    elif category not in (None, JSON_STRUCTURE_CATEGORY):
        return None
    call_id = _claude_attempt_call_id(job_id, evidence, attempt)
    model_id = attempt.get("model_id")
    response_sha256 = attempt.get("response_sha256")
    if (
        call_id is None
        or not isinstance(model_id, str)
        or not model_id.strip()
        or not isinstance(response_sha256, str)
        or HASH.fullmatch(response_sha256) is None
    ):
        return None
    return ClaudeReplyFailure(call_id, model_id, response_sha256, payload)


def _all_claude_reply_refusals(evidence: Mapping[str, Any]) -> bool:
    """Every attempt is a Claude reply the application refused, in a sequence the planner makes.

    A refused reply is a ``response_failure`` without provider failure detail whose category is
    exactly ``json_structure`` or ``payload_validation``. A provider failure, refusal, rate limit,
    deadline, missing category or other provider anywhere in the job is not one.
    """

    attempts = evidence.get("attempts")
    return (
        isinstance(attempts, list)
        and bool(attempts)
        and all(
            isinstance(attempt, Mapping)
            and attempt.get("provider_id") == PROVIDER_CLAUDE
            and type(attempt.get("index")) is int
            and attempt["index"] == position
            and attempt.get("outcome") == PlannerAttemptOutcome.RESPONSE_FAILURE.value
            and attempt.get("provider_failure_detail") is None
            and type(attempt.get("schema_error_category")) is str
            and attempt["schema_error_category"] in CLAUDE_REPLY_CATEGORIES
            for position, attempt in enumerate(attempts)
        )
        and _claude_attempt_order(attempts)
    )


def _claude_attempt_order(attempts: list[Any]) -> bool:
    """The kinds follow what the planner can issue: first (or fallback), one repair, fresh calls.

    A fresh call repeats the first question, so it never follows a fallback attempt.
    """

    kinds = [attempt.get("attempt") for attempt in attempts]
    head = kinds[0]
    rest = kinds[1:]
    if head not in (PlannerAttemptKind.NORMAL.value, PlannerAttemptKind.FALLBACK.value):
        return False
    if rest[:1] == [PlannerAttemptKind.REPAIR.value]:
        rest = rest[1:]
    return all(kind == PlannerAttemptKind.FRESH.value for kind in rest) and (
        head == PlannerAttemptKind.NORMAL.value or not rest
    )


def _keyword_judge_reply_failed(
    record: Mapping[str, Any], retrieval: Mapping[str, Any], row: Mapping[str, Any]
) -> bool:
    """Identify the single trusted keyword-reader call that left the job with no sends."""

    judged = retrieval.get("keyword_judge")
    payload = record.get("reference_payload")
    repair = retrieval.get("mixed_span_repair")
    if (
        row["cause"] != CAUSE_NONE_SENT
        or row["zero_reason"] != NO_REQUESTABLE_KEYWORDS
        # The reader call ID is shared by both kinds of reader. A job with an image reading
        # or multiple keyword reads cannot identify the refused call from the legacy receipt.
        or "image_reading" in record
        or (
            repair is not None
            and (
                not isinstance(repair, Mapping)
                or type(repair.get("reader_calls")) is not int
                or repair["reader_calls"] != 1
                or repair.get("rejudge_reply_sha256") is not None
            )
        )
        or not isinstance(judged, Mapping)
        or judged.get("ledger_mode") != TRUSTED_JUDGE_MODE
        or type(judged.get("asked")) is not int
        or judged["asked"] < 1
        or not isinstance(payload, Mapping)
    ):
        return False
    judge = judged.get("judge")
    counts = [payload.get(key) for key in ("sent", "user_sent", "wire_sent")]
    return (
        all(type(count) is int and count == 0 for count in counts)
        and isinstance(judge, Mapping)
        and judge.get("status") == "failed"
        and judge.get("failure") == KEYWORD_JUDGE_RESPONSE_FAILURE
        and type(judge.get("calls")) is int
        and judge["calls"] == 1
        and judge.get("unknown_policy") == "exclude"
        and judge.get("verdicts") == {}
        and "reply_sha256" in judge
        and judge["reply_sha256"] is None
        and "model" in judge
        and judge["model"] is None
    )


def pool_outcomes_resolvable(selection: Mapping[str, Any], record: Mapping[str, Any]) -> bool:
    """Every requirement ended with the pool unavailable or the service's own pool deadline.

    ``pool_unavailable`` (the client could not obtain a pool) is accepted as recorded.
    ``pool_failed`` is accepted only for the deadline detail, read from the job's own stored
    per-keyword record (one row per requirement, outcome agreeing with the catalogue map); any
    other detail, a missing or non-string one, or a missing/duplicate row is a different defect.
    """

    failed = [req for req, outcome in selection.items() if outcome == POOL_FAILED]
    if any(outcome not in (POOL_UNAVAILABLE, POOL_FAILED) for outcome in selection.values()):
        return False
    if not failed:
        return True
    stored = record.get("concept_selection")
    rows = stored.get("keywords") if isinstance(stored, Mapping) else None
    if not isinstance(rows, list) or not all(isinstance(item, Mapping) for item in rows):
        return False
    for req in failed:
        mine = [item for item in rows if item.get("requirement_id") == req]
        if len(mine) != 1:
            return False
        detail = mine[0].get("detail")
        if (
            mine[0].get("outcome") != POOL_FAILED
            or type(detail) is not str
            or detail != POOL_RETRIEVAL_TIMEOUT
        ):
            return False
    return True


def _concept_pool_unavailable(
    record: Mapping[str, Any], retrieval: Mapping[str, Any], row: Mapping[str, Any], job_id: str
) -> bool:
    """The stored bundle stages enumerate requests independently of the outcome map."""
    if (
        row["cause"] != CAUSE_NONE_SENT
        or row["zero_reason"] != REASON_UNRECORDED
        or retrieval.get("status") != "text_only"
        or "failure" not in retrieval
        or retrieval["failure"] is not None
        or not _is_hash(retrieval.get("bundle_sha256"))
    ):
        return False
    stages = retrieval.get("stages")
    selection = retrieval.get("catalogue_selection")
    trim = retrieval.get("reference_trim")
    payload = record.get("reference_payload")
    if (
        not isinstance(stages, Mapping)
        or not isinstance(selection, Mapping)
        or not isinstance(trim, Mapping)
        or not isinstance(payload, Mapping)
    ):
        return False
    requested = stages.get("requested")
    return (
        stages.get("job_id") == job_id
        and stages.get("bundle_sha256") == retrieval["bundle_sha256"]
        and stages.get("kept") == []
        and isinstance(requested, list)
        and bool(requested)
        and all(isinstance(item, str) and re.fullmatch(REGISTRY_ID, item) for item in requested)
        and len(requested) == len(selection)
        and set(requested) == set(selection)
        and pool_outcomes_resolvable(selection, record)
        and trim.get("sent") == []
        and trim.get("dropped") == []
        and reference_trim_problem(retrieval) is None
        and payload.get("dropped") == {}
        and all(
            type(payload.get(key)) is int and payload[key] == 0
            for key in ("sent", "user_sent", "wire_sent")
        )
    )


def read_job(
    job_dir: Path,
    limit: int,
    *,
    job_file: str,
    terminal_file: str,
    project_root: Path | None = None,
    receipt: BoundReceipt | None = None,
) -> JobBytes:
    if receipt is None:
        receipt = read_bound_receipt(
            job_dir,
            limit,
            job_file=job_file,
            terminal_file=terminal_file,
            project_root=project_root,
        )
    if receipt.planned.kind == KIND_EDIT:
        raise ResolutionRefusal(CODE_INELIGIBLE, kind=KIND_EDIT)
    job = receipt.job
    record = job["record"]
    raw_retrieval = record.get("retrieval")
    retrieval = raw_retrieval if isinstance(raw_retrieval, Mapping) else {}
    # The early untrusted-planner refusal and a retrieval-client failure are disjoint. A reply
    # whose quotes did not bind leaves no entity (or an unbound one), not a missing reading.
    planner_retrieval = (
        retrieval.get("status") == "unavailable"
        and retrieval.get("ledger_mode") == LEDGER_MODE
        and retrieval.get("cause") in (MODEL_READING_MISSING, NO_MENTIONS, MODEL_QUOTE_UNBOUND)
    )
    abort_evidence = _planning_abort_evidence(receipt)
    planner_failure = _planner_failure_code(record, retrieval) if planner_retrieval else None
    reply_failure = None
    if abort_evidence is not None:
        attribution = _untrusted_planner_attribution(abort_evidence)
        if attribution is not None:
            if _claude_planner_bad_request(abort_evidence, attribution):
                planner_failure = CLAUDE_PROVIDER_FAILURE
            elif job.get("reason_code") == PLANNER_IDENTITY_MISSING:
                reply_failure = _claude_reply_failure(abort_evidence, attribution, receipt.job_id)
                if reply_failure is not None:
                    planner_failure = (
                        CLAUDE_PAYLOAD_FAILURE
                        if reply_failure.payload_validation
                        else CLAUDE_RESPONSE_FAILURE
                    )
    row = row_of(job, job_dir / job_file, job_dir.parent)
    return JobBytes(
        job_sha256=receipt.job_sha256,
        terminal_sha256=receipt.terminal_sha256,
        job_id=receipt.job_id,
        case_id=job_dir.name,
        prompt_sha256=receipt.planned.prompt_sha256,
        failure=None if planner_retrieval else retrieval.get("failure"),
        created_at=job.get("created_at"),
        terminal_at=job.get("terminal_at"),
        row=row,
        planner_failure=planner_failure,
        config_sha256=job.get("config_sha256"),
        claude_reply_failure=reply_failure,
        claude_keyword_judge_failed=_keyword_judge_reply_failed(record, retrieval, row),
        concept_pool_unavailable=_concept_pool_unavailable(record, retrieval, row, receipt.job_id),
        claude_config_failure=_claude_config_failure(
            abort_evidence if job.get("reason_code") == PLANNER_IDENTITY_MISSING else None,
            receipt.job_id,
            planner_failure,
        ),
    )


def read_resolution(job_dir: Path, config: PmResolutionConfig, limit: int) -> dict[str, Any] | None:
    """The parsed resolution file beside a job, ``None`` when there is none."""

    path = job_dir / config.file_name
    if not os.path.lexists(path):
        return None
    return _object(_regular_bytes(path, limit, CODE_INVALID), config.file_name, CODE_INVALID)


@dataclass(frozen=True, slots=True)
class AppliedResolution:
    """A resolution that lifted one finding; reported on every run (never silent)."""

    job_id: str
    failure_code: str
    fix_commit: str | None
    matched_fix_paths: tuple[str, ...]
    head: str | None
    evidence_path: str
    evidence_sha256: str
    kind: str | None
    fix_config: Mapping[str, Any] | None = None
    knowledge_profile: Mapping[str, Any] | None = None

    def as_json(self) -> dict[str, Any]:
        fix: dict[str, Any]
        if self.knowledge_profile is not None:
            fix = {"knowledge_profile": dict(self.knowledge_profile)}
        elif self.fix_config is not None:
            fix = {"fix_config": dict(self.fix_config)}
        else:
            fix = {
                "fix_commit": self.fix_commit,
                "matched_fix_paths": list(self.matched_fix_paths),
                "head": self.head,
            }
        return {
            "job_id": self.job_id,
            "failure_code": self.failure_code,
            **fix,
            "evidence_path": self.evidence_path[:MAX_ECHO_CHARS],
            "evidence_sha256": self.evidence_sha256,
            **({"kind": self.kind} if self.kind is not None else {}),
        }


def _is_hash(value: object) -> bool:
    return isinstance(value, str) and HASH.fullmatch(value) is not None


def _file_binding_ok(value: object) -> bool:
    return (
        isinstance(value, Mapping)
        and set(value) == EVIDENCE_KEYS
        and isinstance(value["path"], str)
        and bool(value["path"])
        and _is_hash(value["sha256"])
    )


def _config_shape_ok(value: object) -> bool:
    return (
        isinstance(value, Mapping)
        and frozenset(value) in (FIX_CONFIG_KEYS, FIX_CONFIG_KEYS | {"failed_call"})
        and _file_binding_ok({"path": value["path"], "sha256": value["sha256"]})
        and all(isinstance(value[key], str) for key in ("key", "old_value", "new_value"))
        and _is_hash(value["environment_sha256"])
        and _file_binding_ok(value["archive"])
        and ("failed_call" not in value or _file_binding_ok(value["failed_call"]))
    )


def _shape_problem(document: Mapping[str, Any]) -> list[str]:
    pool_fix = document.get("kind") == CONCEPT_POOL_UNAVAILABLE
    config_fix = "fix_config" in document
    profile_keys = (RESOLUTION_KEYS - {"fix_commit"}) | {"kind"}
    allowed: tuple[frozenset[str], ...]
    if pool_fix:
        allowed = (profile_keys | {"knowledge_profile"},)
    elif config_fix:
        allowed = (profile_keys | {"fix_config"},)
    else:
        allowed = (RESOLUTION_KEYS, RESOLUTION_KEYS | {"kind"})
    if frozenset(document) not in allowed:
        return ["keys"]
    reason = document["reason"]
    checks = {
        "schema": document["schema"] == RESOLUTION_SCHEMA,
        "kind": "kind" not in document
        or document["kind"] in (PLANNER_FAILURE, KEYWORD_JUDGE_FAILURE, CONCEPT_POOL_UNAVAILABLE),
        "resolves": document["resolves"] == RESOLVES,
        "written_by": document["written_by"] == WRITER,
        "reason": isinstance(reason, str) and bool(reason.strip()),
        "decided_at": instant_seconds(document["decided_at"]) is not None,
        "original_prompt_sha256": _is_hash(document["original_prompt_sha256"]),
        "job_record_sha256": _is_hash(document["job_record_sha256"]),
        "terminal_sha256": _is_hash(document["terminal_sha256"]),
        "job_id": isinstance(document["job_id"], str),
        "case_id": isinstance(document["case_id"], str),
        "failure_code": isinstance(document["failure_code"], str),
        "evidence": _file_binding_ok(document["evidence"]),
    }
    if pool_fix:
        checks["knowledge_profile"] = _file_binding_ok(document["knowledge_profile"])
    elif config_fix:
        checks["fix_config"] = _config_shape_ok(document["fix_config"])
    else:
        checks["fix_commit"] = isinstance(document["fix_commit"], str) and (
            COMMIT.fullmatch(document["fix_commit"]) is not None
        )
    return sorted(name for name, ok in checks.items() if not ok)


def _evidence(
    root: Path, job_dir: Path, evidence: Mapping[str, Any], config: PmResolutionConfig
) -> tuple[Path, bytes]:
    """The evidence file: configured root, regular, non-empty, outside the job directory."""

    located: Path | None = None
    for area in config.evidence_roots:
        try:
            located = project_path(root, evidence["path"], area=Path(area))
            break
        except ToolError:
            continue
    if located is None:
        raise ResolutionRefusal(CODE_EVIDENCE, error="outside_configured_roots")
    try:
        info = located.lstat()
    except FileNotFoundError as error:
        raise ResolutionRefusal(CODE_EVIDENCE_MISSING) from error
    except OSError as error:
        raise ResolutionRefusal(CODE_EVIDENCE, error=type(error).__name__) from error
    if not stat.S_ISREG(info.st_mode):
        raise ResolutionRefusal(CODE_EVIDENCE, error="not_a_regular_file")
    if info.st_size < 1 or info.st_size > config.max_evidence_bytes:
        raise ResolutionRefusal(CODE_EVIDENCE, error="size_out_of_bounds")
    if located.is_relative_to(job_dir.resolve()):
        raise ResolutionRefusal(CODE_EVIDENCE, error="inside_the_job_directory")
    try:
        data = read_bounded(located, config.max_evidence_bytes)
    except (OSError, ToolError) as error:
        raise ResolutionRefusal(CODE_EVIDENCE, error=type(error).__name__) from error
    if hashlib.sha256(data).hexdigest() != evidence["sha256"]:
        raise ResolutionRefusal(CODE_EVIDENCE_HASH)
    return located, data


def _profile_format(data: bytes) -> str:
    try:
        profile = strict_yaml_mapping(data, code=CODE_CONFIG)
    except ToolError as error:
        raise ResolutionRefusal(CODE_CONFIG, error="profile_yaml_invalid") from error
    claude = profile.get("claude")
    value = claude.get("response_format_mode") if isinstance(claude, Mapping) else None
    if not isinstance(value, str) or value not in CLAUDE_FORMAT_MODES:
        raise ResolutionRefusal(CODE_CONFIG, error="profile_value_invalid")
    # A profile written before the per-role map existed has no key and so no override.
    overrides = claude.get("role_response_format_modes", {}) if isinstance(claude, Mapping) else {}
    if not isinstance(overrides, Mapping) or any(
        type(role) is not str or role not in CLAUDE_CALL_ROLES or mode not in CLAUDE_FORMAT_MODES
        for role, mode in overrides.items()
    ):
        raise ResolutionRefusal(CODE_CONFIG, error="profile_value_invalid")
    # The fix targets the planner, so bind the mode the planner call resolves to, by the same rule
    # the client uses.
    return resolve_response_format_mode(value, overrides, PLANNER_ROLE)  # type: ignore[arg-type]


def _current_profile(root: Path, name: str, limit: int) -> tuple[str, bytes]:
    try:
        path = project_path(root, name, area=Path("configs"))
    except ToolError as error:
        raise ResolutionRefusal(CODE_CONFIG, error="profile_path_invalid") from error
    return path.relative_to(root.resolve()).as_posix(), _regular_bytes(path, limit, CODE_CONFIG)


def _knowledge_profile_path(root: Path, name: str, config: PmResolutionConfig) -> Path:
    if plain_relative(name, 1):
        candidate = Path(name)
        for area in map(Path, config.knowledge_profile_roots):
            if candidate != area and candidate.is_relative_to(area):
                try:
                    return project_path(root, name, area=area)
                except (OSError, ToolError) as error:
                    raise ResolutionRefusal(
                        CODE_CONFIG, error="knowledge_profile_path_invalid"
                    ) from error
    raise ResolutionRefusal(CODE_CONFIG, error="knowledge_profile_path_invalid")


def bind_knowledge_profile(root: Path, name: str, config: PmResolutionConfig) -> dict[str, str]:
    path = _knowledge_profile_path(root, name, config)
    data = _regular_bytes(path, config.max_evidence_bytes, CODE_CONFIG)
    return {
        "path": path.relative_to(root.resolve()).as_posix(),
        "sha256": hashlib.sha256(data).hexdigest(),
    }


def _check_knowledge_profile(
    root: Path, binding: Mapping[str, Any], config: PmResolutionConfig
) -> None:
    path = _knowledge_profile_path(root, binding["path"], config)
    data = _regular_bytes(path, config.max_evidence_bytes, CODE_CONFIG)
    if (
        path.relative_to(root.resolve()).as_posix() != binding["path"]
        or hashlib.sha256(data).hexdigest() != binding["sha256"]
    ):
        raise ResolutionRefusal(CODE_CONFIG, error="knowledge_profile_digest_mismatch")
    try:
        resolved = load_service_settings(path, root, "knowledge", encoded=data)
    except (ConfigurationError, OSError) as error:
        raise ResolutionRefusal(CODE_CONFIG, error="knowledge_profile_invalid") from error
    knowledge = resolved.settings.knowledge
    if knowledge is None or knowledge.concept_pool is None:
        raise ResolutionRefusal(CODE_CONFIG, error="knowledge_concept_pool_missing")


def _run_environment(root: Path, job_dir: Path, limit: int) -> bytes:
    try:
        path = project_path(root, job_dir.parent / ENVIRONMENT_FILE)
    except ToolError as error:
        raise ResolutionRefusal(CODE_CONFIG, error="historical_environment_path_invalid") from error
    return _regular_bytes(path, limit, CODE_CONFIG)


def file_binding(root: Path, name: str, limit: int) -> dict[str, str]:
    path = project_path(root, name)
    raw = _regular_bytes(path, limit, CODE_EVIDENCE)
    return {
        "path": path.relative_to(root.resolve()).as_posix(),
        "sha256": hashlib.sha256(raw).hexdigest(),
    }


def build_config_fix(
    root: Path,
    job_dir: Path,
    config: PmResolutionConfig,
    *,
    profile: str,
    archive: str,
    failed_call: str | None,
) -> dict[str, Any]:
    """Candidate bindings for the PM writer. The gate checks each independently."""
    limit = config.max_evidence_bytes
    relative, current = _current_profile(root, profile, limit)
    archive_binding = file_binding(root, archive, limit)
    _, historical = _evidence(root, job_dir, archive_binding, config)
    return {
        "path": relative,
        "key": CLAUDE_FORMAT_KEY,
        "old_value": _profile_format(historical),
        "new_value": _profile_format(current),
        "sha256": hashlib.sha256(current).hexdigest(),
        "archive": archive_binding,
        "environment_sha256": hashlib.sha256(_run_environment(root, job_dir, limit)).hexdigest(),
        **(
            {"failed_call": file_binding(root, failed_call, limit)}
            if failed_call is not None
            else {}
        ),
    }


def _claude_call(data: bytes, state: str, *, role: str, prefix: str) -> dict[str, Any]:
    call = _object(data, "Claude call evidence", CODE_EVIDENCE)
    receipt = call.get("receipt")
    if (
        call.get("schema_version") != "claude-call-evidence-v1"
        or call.get("role") != role
        or call.get("state") != state
        or not isinstance(call.get("call_id"), str)
        or not call["call_id"].startswith(prefix)
        or not _is_hash(call.get("request_sha256"))
        or not isinstance(receipt, Mapping)
        or receipt.get("provider_id") != PROVIDER_CLAUDE
    ):
        raise ResolutionRefusal(CODE_EVIDENCE, error="claude_call_shape")
    return call


def _planner_call(data: bytes, state: str) -> dict[str, Any]:
    return _claude_call(data, state, role="planner", prefix="claude-planner:")


def _check_verified_reply(receipt: Mapping[str, Any]) -> None:
    if (
        receipt.get("response_identity_verified") is not True
        or receipt.get("stop_reason") != "end_turn"
        or receipt.get("api_error") is not None
    ):
        raise ResolutionRefusal(CODE_EVIDENCE, error="claude_reply_not_verified")


def _check_claude_reply_call(raw: bytes, failure: ClaudeReplyFailure) -> None:
    call = _planner_call(raw, "succeeded")
    receipt = call["receipt"]
    _check_verified_reply(receipt)
    if (
        call["call_id"] != failure.call_id
        or receipt.get("model_id") != failure.model_id
        or receipt.get("response_sha256") != failure.response_sha256
    ):
        raise ResolutionRefusal(CODE_MISMATCH, fields=["claude_call"])


def _check_keyword_judge_call(raw: bytes, job_id: str) -> None:
    call = _claude_call(raw, "succeeded", role=READER_ROLE, prefix=f"audit-{PROVIDER_CLAUDE}:")
    receipt = call["receipt"]
    _check_verified_reply(receipt)
    model_id = receipt.get("model_id")
    call_id = CLAUDE_READER_CALL_ID.fullmatch(call["call_id"])
    if (
        call_id is None
        or not isinstance(model_id, str)
        or not model_id.strip()
        or not _is_hash(receipt.get("response_sha256"))
        or receipt.get("images") != []
    ):
        raise ResolutionRefusal(CODE_EVIDENCE, error="claude_keyword_judge_call_shape")
    # The older reader receipt has no response hash in the job. Its native ID binds the owner.
    if call_id[1] != hashlib.sha256(job_id.encode()).hexdigest()[:32]:
        raise ResolutionRefusal(CODE_MISMATCH, fields=["claude_call"])


def _check_config_fix(
    fix: Mapping[str, Any],
    raw_diagnostic: bytes,
    job: JobBytes,
    failure: ClaudeConfigFailure,
    root: Path,
    job_dir: Path,
    config: PmResolutionConfig,
) -> None:
    targets = config.planner_provider_config_fixes.get(fix["key"], ())
    if not targets or fix["new_value"] not in targets or fix["old_value"] == fix["new_value"]:
        raise ResolutionRefusal(CODE_CONFIG, error="profile_transition_not_allowed")
    limit = config.max_evidence_bytes
    relative, current = _current_profile(root, fix["path"], limit)
    if relative != fix["path"] or hashlib.sha256(current).hexdigest() != fix["sha256"]:
        raise ResolutionRefusal(CODE_CONFIG, error="profile_digest_mismatch")
    if _profile_format(current) != fix["new_value"]:
        raise ResolutionRefusal(CODE_CONFIG, error="profile_value_mismatch")
    environment_data = _run_environment(root, job_dir, limit)
    environment = _object(environment_data, ENVIRONMENT_FILE, CODE_CONFIG)
    if (
        hashlib.sha256(environment_data).hexdigest() != fix["environment_sha256"]
        or environment.get("config") != relative
        or not _is_hash(job.config_sha256)
        or environment.get("runtime_config_sha256") != job.config_sha256
        or environment.get("config_file_sha256") != fix["archive"]["sha256"]
    ):
        raise ResolutionRefusal(CODE_CONFIG, error="historical_profile_unbound")
    _, archived = _evidence(root, job_dir, fix["archive"], config)
    if _profile_format(archived) != fix["old_value"] or fix["old_value"] != CLAUDE_SCHEMA_MODE:
        raise ResolutionRefusal(CODE_CONFIG, error="historical_value_mismatch")

    diagnosis = _planner_call(raw_diagnostic, "api_error")
    api_error = diagnosis["receipt"].get("api_error")
    if (
        not isinstance(api_error, Mapping)
        or api_error.get("type") != "invalid_request_error"
        or api_error.get("message") != CLAUDE_COMPILER_ERROR
        or not isinstance(api_error.get("request_id"), str)
        or CLAUDE_REQUEST_ID.fullmatch(api_error["request_id"]) is None
    ):
        raise ResolutionRefusal(CODE_EVIDENCE, error="claude_schema_400_unproven")
    if failure.needs_diagnostic:
        if "failed_call" not in fix:
            raise ResolutionRefusal(CODE_EVIDENCE_MISSING, error="failed_claude_call")
        _, original = _evidence(root, job_dir, fix["failed_call"], config)
        call = _planner_call(original, "ambiguous")
        if (
            call["call_id"] != failure.call_id
            or diagnosis["call_id"] == call["call_id"]
            or diagnosis["request_sha256"] != call["request_sha256"]
        ):
            raise ResolutionRefusal(CODE_MISMATCH, fields=["claude_call"])
    elif "failed_call" in fix or diagnosis["call_id"] != failure.call_id:
        raise ResolutionRefusal(CODE_MISMATCH, fields=["claude_call"])


def validate_resolution_artifacts(
    document: Mapping[str, Any],
    job: JobBytes,
    *,
    root: Path,
    job_dir: Path,
    config: PmResolutionConfig,
    git: FixSource,
    now_seconds: float,
) -> AppliedResolution:
    """Validate the sidecar and its evidence for the writer and the incoming gate."""

    bad = _shape_problem(document)
    if bad:
        raise ResolutionRefusal(CODE_INVALID, fields=bad)
    bound = {
        "job_id": document["job_id"] == job.job_id,
        "case_id": document["case_id"] == job.case_id,
        "original_prompt_sha256": document["original_prompt_sha256"] == job.prompt_sha256,
        "job_record_sha256": document["job_record_sha256"] == job.job_sha256,
        "terminal_sha256": document["terminal_sha256"] == job.terminal_sha256,
    }
    mismatch = sorted(name for name, ok in bound.items() if not ok)
    if mismatch:
        raise ResolutionRefusal(CODE_MISMATCH, fields=mismatch)
    row = job.row
    kind = document.get("kind")
    planner = kind == PLANNER_FAILURE
    keyword_judge = kind == KEYWORD_JUDGE_FAILURE
    pool_fix = kind == CONCEPT_POOL_UNAVAILABLE
    fix_config = document.get("fix_config")
    config_failure = job.claude_config_failure if fix_config is not None else None
    code: object
    fix_paths: tuple[str, ...] | None = None
    if pool_fix:
        code = POOL_UNAVAILABLE if job.concept_pool_unavailable else None
    elif fix_config is not None:
        code = config_failure.code if planner and config_failure is not None else None
    elif planner:
        code = job.planner_failure
        fix_paths = (
            config.planner_provider_fix_paths
            if code in (CLAUDE_PROVIDER_FAILURE, CLAUDE_RESPONSE_FAILURE)
            else config.planner_fix_paths
        )
        # CLAUDE_PAYLOAD_FAILURE (decision 933) is a planner defect: planner paths, not provider's.
    elif keyword_judge:
        code = KEYWORD_JUDGE_RESPONSE_FAILURE if job.claude_keyword_judge_failed else None
        fix_paths = config.planner_provider_fix_paths
    else:
        code = job.failure
        fix_paths = config.eligible_failures.get(code) if isinstance(code, str) else None
    # The cause comes from the job's own record; the resolution only has to agree with it.
    if (
        not isinstance(code, str)
        or code != document["failure_code"]
        or (not pool_fix and fix_config is None and fix_paths is None)
        # Decision 740: a recorded retrieval failure is the typed form of the old unrecorded
        # zero; eligibility still needs the operator's failure code to match (never widened).
        or (
            kind is None
            and (
                row["cause"] != CAUSE_NONE_SENT
                or not (
                    row["zero_reason"] == REASON_UNRECORDED
                    or (
                        isinstance(row["zero_reason"], str)
                        and row["zero_reason"].startswith(RETRIEVAL_FAILED_PREFIX)
                    )
                )
            )
        )
    ):
        raise ResolutionRefusal(CODE_INELIGIBLE, cause=row["cause"], zero_reason=row["zero_reason"])
    created = instant_seconds(job.created_at)
    terminal = instant_seconds(job.terminal_at)
    decided = instant_seconds(document["decided_at"])
    if created is None or terminal is None or created <= 0 or terminal < created:
        raise ResolutionRefusal(CODE_TERMINAL)
    assert decided is not None
    limit = now_seconds + config.max_future_skew_seconds
    if not terminal <= decided <= limit or (pool_fix and decided == terminal):
        raise ResolutionRefusal(CODE_TIME, error="decided_at_out_of_order")
    evidence, raw = _evidence(root, job_dir, document["evidence"], config)
    evidence_path = evidence.relative_to(root.resolve()).as_posix()
    if pool_fix:
        knowledge_profile = document["knowledge_profile"]
        _check_knowledge_profile(root, knowledge_profile, config)
        if git.is_tracked(evidence_path):
            raise ResolutionRefusal(CODE_EVIDENCE, error="tracked_by_git")
        return AppliedResolution(
            job_id=job.job_id,
            failure_code=code,
            fix_commit=None,
            matched_fix_paths=(),
            head=None,
            evidence_path=evidence_path,
            evidence_sha256=document["evidence"]["sha256"],
            kind=CONCEPT_POOL_UNAVAILABLE,
            knowledge_profile=knowledge_profile,
        )
    if fix_config is not None:
        assert config_failure is not None
        _check_config_fix(fix_config, raw, job, config_failure, root, job_dir, config)
        return AppliedResolution(
            job_id=job.job_id,
            failure_code=code,
            fix_commit=None,
            matched_fix_paths=(),
            head=None,
            evidence_path=evidence_path,
            evidence_sha256=document["evidence"]["sha256"],
            kind=PLANNER_FAILURE,
            fix_config=fix_config,
        )
    assert fix_paths is not None
    if planner and code in CLAUDE_REPLY_CODES:
        reply_failure = job.claude_reply_failure
        if reply_failure is None or reply_failure.payload_validation != (
            code == CLAUDE_PAYLOAD_FAILURE
        ):
            raise ResolutionRefusal(CODE_INELIGIBLE)
        _check_claude_reply_call(raw, reply_failure)
    if keyword_judge:
        _check_keyword_judge_call(raw, job.job_id)
    if git.is_tracked(evidence_path):
        raise ResolutionRefusal(CODE_EVIDENCE, error="tracked_by_git")
    facts = git.fix_facts(document["fix_commit"], fix_paths)
    if kind is not None:
        # Git also supports directory pathspecs for infrastructure fixes. These paths are exact.
        if not any(path in fix_paths for path in facts.matched_paths):
            raise ResolutionRefusal(CODE_FIX_PATH)
        if facts.committer_seconds >= now_seconds:
            raise ResolutionRefusal(CODE_TIME, error="commit_does_not_precede_rerun")
    if not terminal <= facts.committer_seconds <= decided:
        raise ResolutionRefusal(CODE_TIME, error="commit_time_out_of_order")
    return AppliedResolution(
        job_id=job.job_id,
        failure_code=code,
        fix_commit=document["fix_commit"],
        matched_fix_paths=facts.matched_paths,
        head=facts.head,
        evidence_path=evidence_path,
        evidence_sha256=document["evidence"]["sha256"],
        kind=kind,
    )


def check_resolution(
    document: Mapping[str, Any],
    job: JobBytes,
    *,
    root: Path,
    job_dir: Path,
    config: PmResolutionConfig,
    git: FixSource,
    now_seconds: float,
    runtime_profile: ResolvedRuntimeSettings | None = None,
) -> AppliedResolution:
    """Apply a resolution to the incoming run after checking its bound artifacts."""

    resolution = validate_resolution_artifacts(
        document, job, root=root, job_dir=job_dir, config=config, git=git, now_seconds=now_seconds
    )
    fix = resolution.fix_config
    if fix is not None:
        if runtime_profile is None or runtime_profile.config_path is None:
            raise ResolutionRefusal(CODE_CONFIG, error="incoming_profile_missing")
        if runtime_profile.config_path != root.resolve() / fix["path"]:
            raise ResolutionRefusal(CODE_CONFIG, error="incoming_profile_mismatch")
        # Artifact validation allows only CLAUDE_FORMAT_KEY and an allowlisted new_value.
        claude = runtime_profile.settings.claude
        if (
            claude is None
            or claude.effective_response_format_mode(PLANNER_ROLE) != fix["new_value"]
        ):
            raise ResolutionRefusal(CODE_CONFIG, error="incoming_profile_value_mismatch")
    return resolution
