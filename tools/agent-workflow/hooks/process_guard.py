"""PreToolUse hook: block Bash/PowerShell commands that stop processes other than by explicit numeric PID.

Footer rule 12: stop only processes you started, by the PID you recorded; never kill by name or
command-line match. Standard library only (runs with `python -B -I`). Reads the hook JSON on stdin;
exit 2 with a short stderr reason blocks the tool call (documented PreToolUse contract), exit 0 allows.

This is a safety net against accidents (name/wildcard/pipeline kills), not a sandbox: code that stops
processes from inside an interpreter (`python -c "os.kill(...)"`) is not inspected.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import sys
from pathlib import Path

GUARDED_TOOLS = {"Bash", "PowerShell"}
MAX_DEPTH = 4
RULE = "Footer rule 12: stop only processes you started, by the PID you recorded; never by name, image or command-line match."
HINT = "Use an explicit numeric PID: `Stop-Process -Id <n>` / `taskkill /PID <n>` / `kill <n>`."
# State directory: AGENT_WORKFLOW_STATE_DIR, else <project root>/.tmp/pm-state (root = three levels above this file).
STATE_DIR = Path(
    os.environ.get("AGENT_WORKFLOW_STATE_DIR")
    or Path(__file__).resolve().parents[3] / ".tmp" / "pm-state"
)
LOG = STATE_DIR / "process-guard.log"

NAME_KILLERS = {"pkill", "killall", "killall5", "skill"}
PS_KILL = {"stop-process", "spps"}
NUMERIC_ONLY = {"pskill", "pskill64", "tskill"}
NUMERIC_ONLY_OPTS = {"-t", "-x", "/a", "/v", "-nobanner", "/?", "-?"}
WRAPPERS = {
    "sudo",
    "xargs",
    "env",
    "command",
    "exec",
    "nohup",
    "time",
    "call",
    "start",
    "then",
    "do",
    "else",
    "elif",
    "if",
    "while",
    "until",
    "!",
    "&",
    ".",
    "builtin",
    "stdbuf",
    "nice",
    "ionice",
    "timeout",
    "start-process",
    "saps",
    "invoke-expression",
    "iex",
    "eval",
    "wsl",
    "invoke-command",
    "icm",
    "foreach-object",
    "%",
    "foreach",
    "where-object",
}
SHELLS = {
    "powershell": "ps",
    "pwsh": "ps",
    "bash": "bash",
    "sh": "bash",
    "zsh": "bash",
    "dash": "bash",
    "cmd": "cmd",
}
SHELL_C_OPTS = {"-c", "-command", "-commandwithargs", "/c", "/k", "/r", "-lc", "-ec", "-cwa"}
ENCODED_OPTS = {"-e", "-ec", "-enc", "-encodedcommand"}
# PowerShell accepts any unambiguous prefix of a parameter name (about_PowerShell_exe); aliases are explicit.
PS_COMMAND_NAMES = ("-command", "-commandwithargs")
PS_COMMAND_ALIASES = {"-cwa", "-ec"}
PS_ENCODED_NAMES = ("-encodedcommand",)
PS_ENCODED_ALIASES = {"-ec"}
CMD_COMMAND_OPT = re.compile(r"^/[ckr]", re.I)  # cmd takes the text glued to /c as the command
PS_SWITCHES = {"-force", "-passthru", "-confirm", "-whatif", "-verbose", "-debug"}
PS_VALUE_OPTS = {
    "-erroraction": {"silentlycontinue", "stop", "continue", "ignore", "inquire", "suspend"}
}
PS_VALUE_OPTS["-ea"] = PS_VALUE_OPTS["-erroraction"]
TASKKILL_SWITCHES = {"f", "t"}
SEPARATORS = ";|&(){}\n"

# Whole-text patterns for process termination that is not a command word.
TEXT_PATTERNS = [
    (
        re.compile(r"(\$\w+|\$_|\)|\]|\})\s*\.\s*['\"]?(kill|terminate)['\"]?\s*\(", re.I),
        "calls .Kill()/.Terminate() on a process object",
    ),
    (
        re.compile(r"\|\s*(%|foreach(-object)?)\s+(-memberName\s+)?kill\b", re.I),
        "pipes processes into ForEach-Object Kill",
    ),
    (
        re.compile(r"-MethodName\s*:?\s*['\"]?terminate\b", re.I),
        "invokes the Terminate method (CIM/WMI)",
    ),
    (
        re.compile(r"\bInvoke-(Cim|Wmi)Method\b.{0,400}?\bterminate\b", re.I | re.S),
        "invokes the Terminate method (CIM/WMI, any parameter spelling)",
    ),
    (
        re.compile(r"(?is)(?=.*\bwin32_process\b)(?=.*\bRemove-(CimInstance|WmiObject)\b)"),
        "removes a Win32_Process through CIM/WMI",
    ),
    (
        re.compile(r"\bwmic\b[^\n]*\bprocess\b[^\n]*\b(delete|call\s+terminate)\b", re.I),
        "wmic process delete/terminate",
    ),
]
LOOSE_VERB = re.compile(
    r"(?<![\w.-])(taskkill|pkill|killall|skill|stop-process|spps|wmic|tskill|pskill)(\.exe)?(?![\w-])",
    re.I,
)
REDIRECT = re.compile(r"^(\*|\d)*[<>]{1,2}&?\S*$")
BARE_REDIRECT = re.compile(r"^(\*|\d)*[<>]{1,2}$")


class Word(str):
    quoted: bool

    def __new__(cls, text: str, quoted: bool = False) -> Word:
        obj = super().__new__(cls, text)
        obj.quoted = quoted
        return obj


def _segments(text: str, shell: str) -> list[tuple[list[Word], bool]]:
    """Split into (words, piped_in) command segments; quotes are removed, redirections dropped."""
    segments: list[tuple[list[Word], bool]] = []
    words: list[Word] = []
    cur: list[str] = []
    cur_quoted = False
    in_word = False
    piped = False
    escape = {"bash": "\\", "ps": "`"}.get(shell)

    def end_word() -> None:
        nonlocal cur, cur_quoted, in_word
        if in_word:
            words.append(Word("".join(cur), cur_quoted))
        cur, cur_quoted, in_word = [], False, False

    def end_segment(pipe: bool) -> None:
        nonlocal words, piped
        end_word()
        if words:
            segments.append((_strip_redirects(words), piped))
            words = []
            piped = pipe
        else:
            piped = piped or pipe

    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c in "\"'":
            j = i + 1
            while j < n and text[j] != c:
                if c == '"' and escape and text[j] == escape and j + 1 < n:
                    j += 1
                j += 1
            cur.append(text[i + 1 : j])
            cur_quoted = in_word = True
            i = j + 1
            continue
        if escape and c == escape and i + 1 < n and text[i + 1] != "\n":
            cur.append(text[i + 1])
            in_word = True
            i += 2
            continue
        if c.isspace() and c != "\n":
            end_word()
        elif c == "&" and ((i > 0 and text[i - 1] in "<>") or (i + 1 < n and text[i + 1] == ">")):
            cur.append(c)
            in_word = True
        elif c in SEPARATORS:
            is_pipe = c == "|" and not (i + 1 < n and text[i + 1] == "|")
            if c == "|" and not is_pipe:
                i += 1
            end_segment(is_pipe)
        else:
            cur.append(c)
            in_word = True
        i += 1
    end_segment(False)
    return segments


def _strip_redirects(words: list[Word]) -> list[Word]:
    out: list[Word] = []
    skip = False
    for w in words:
        if skip:
            skip = False
            continue
        if not w.quoted and REDIRECT.match(w):
            skip = bool(BARE_REDIRECT.match(w))
            continue
        out.append(w)
    return out


def _head(word: str) -> str:
    base = re.split(r"[\\/]", word)[-1].lower()
    return base[:-4] if base.endswith(".exe") else base


def _is_numeric_list(word: str) -> bool:
    parts = [p for p in word.split(",") if p]
    return bool(parts) and all(p.isdigit() for p in parts)


def _check_taskkill(args: list[str]) -> str | None:
    pids = 0
    i = 0
    while i < len(args):
        a = args[i].lower()
        opt = re.sub(r"^(/{1,2}|-)", "", a) if re.match(r"^(/{1,2}|-)", a) else None
        if opt in ("?",):
            i += 1
            continue
        if opt in TASKKILL_SWITCHES:
            i += 1
        elif opt == "pid":
            if i + 1 >= len(args) or not args[i + 1].isdigit():
                return "taskkill /PID needs a literal numeric PID"
            pids += 1
            i += 2
        else:
            return f"taskkill option `{args[i]}` selects processes by name, image or filter"
    if pids == 0 and not any(a in ("/?", "//?", "-?") for a in args):
        return "taskkill without /PID <n>"
    return None


def _check_ps_stop(args: list[str], piped: bool) -> str | None:
    if piped:
        return "Stop-Process/kill receives processes from a pipeline"
    i = 0
    while i < len(args):
        a = args[i]
        low = a.lower()
        if low.startswith("-"):
            name, sep, val = low.partition(":")
            if name in ("-id", "-pid"):
                if sep:
                    if not _is_numeric_list(val):
                        return f"Stop-Process -Id value `{val}` is not a literal PID"
                    i += 1
                elif i + 1 < len(args) and _is_numeric_list(args[i + 1].rstrip(",")):
                    i += 2
                    while i < len(args) and _is_numeric_list(args[i]):
                        i += 1
                else:
                    return "Stop-Process -Id needs literal numeric PIDs"
            elif name in PS_SWITCHES:
                if sep and val not in ("$true", "$false"):
                    return f"Stop-Process option `{a}` has an unexpected value"
                i += 1
            elif name in PS_VALUE_OPTS:
                value = val if sep else (args[i + 1].lower() if i + 1 < len(args) else "")
                if value not in PS_VALUE_OPTS[name]:
                    return f"Stop-Process option `{a}` has an unexpected value"
                i += 1 if sep else 2
            else:
                return f"Stop-Process option `{a}` selects processes by name or object"
        elif _is_numeric_list(a):
            i += 1
        else:
            return f"Stop-Process target `{a}` is not a literal numeric PID"
    return None


def _check_bash_kill(args: list[str], piped: bool) -> str | None:
    if piped:
        return "kill receives its targets from a pipeline"
    i = 0
    have_signal = False
    options_done = False
    while i < len(args):
        a = args[i]
        if not options_done and a == "--":
            options_done = True
        elif not options_done and a.lower() in ("-s", "-n", "--signal") and not have_signal:
            have_signal = True
            i += 1
        elif not options_done and a in (
            "-l",
            "-L",
            "-V",
            "--list",
            "--table",
            "--help",
            "--version",
        ):
            pass
        elif (
            not options_done and not have_signal and re.fullmatch(r"-(\d+|[A-Za-z][A-Za-z0-9]*)", a)
        ):
            have_signal = True
        elif a.isdigit():
            pass
        else:
            return f"kill target `{a}` is not a literal numeric PID (process groups and names are not allowed)"
        i += 1
    return None


def _check_numeric_only(args: list[str], piped: bool) -> str | None:
    if piped:
        return "process killer receives its targets from a pipeline"
    for a in args:
        if a.lower() not in NUMERIC_ONLY_OPTS and not a.isdigit():
            return f"`{a}` is not a literal numeric PID"
    return None


def _ps_opt(arg: str, names: tuple[str, ...], aliases: set[str]) -> tuple[bool, str]:
    """Match a PowerShell parameter by alias or unique-prefix spelling; return (match, `-opt:value` value)."""
    name, _, _value = arg.lower().partition(":")
    if name in aliases or (
        len(name) >= 2 and name.startswith("-") and any(n.startswith(name) for n in names)
    ):
        return True, arg.partition(":")[2]
    return False, ""


def _decode_encoded(args: list[str], ps: bool) -> str | None:
    import base64

    for k, a in enumerate(args):
        matched, glued = (
            _ps_opt(a, PS_ENCODED_NAMES, PS_ENCODED_ALIASES)
            if ps
            else (a.lower() in ENCODED_OPTS, "")
        )
        value = glued or (args[k + 1] if k + 1 < len(args) else "")
        if matched and value:
            try:
                return base64.b64decode(value).decode("utf-16-le")
            except Exception:
                return None
    return None


def _inner_command(args: list[str], shell_kind: str) -> str | None:
    """Return the command text a shell invocation executes via its -c, -Command or /c option, if any."""
    for k, a in enumerate(args):
        rest = args[k + 1 :]
        if shell_kind == "cmd":
            if CMD_COMMAND_OPT.match(a):
                return " ".join(([a[2:]] if a[2:] else []) + rest)
        elif shell_kind == "ps":
            matched, glued = _ps_opt(a, PS_COMMAND_NAMES, PS_COMMAND_ALIASES)
            if matched and (glued or rest):
                return " ".join(([glued] if glued else []) + rest)
        elif a.lower() in SHELL_C_OPTS and rest:
            return " ".join(rest)
    return None


def _classify(text: str, shell: str, depth: int) -> str | None:
    if depth > MAX_DEPTH:
        return None
    for pattern, reason in TEXT_PATTERNS:
        if pattern.search(text):
            return reason
    for words, piped in _segments(text, shell):
        seg_reason = _classify_segment(words, piped, shell, depth)
        if seg_reason:
            return seg_reason
    return None


def _classify_segment(words: list[Word], piped: bool, shell: str, depth: int) -> str | None:
    i = 0
    seen_wrapper = False
    while i < len(words):
        w = str(words[i])
        if re.match(r"^\w+=", w) and not words[i].quoted:
            i += 1
        elif _head(w) in WRAPPERS and not (words[i].quoted and " " in w):
            seen_wrapper = True
            i += 1
        elif seen_wrapper and (w.startswith("-") or w.isdigit()):
            i += 1  # option or count of the wrapper, e.g. `xargs -r kill`, `timeout 5 kill`
        else:
            break
    if i >= len(words):
        return None
    if seen_wrapper and words[i].quoted and re.search(r"\s", words[i]):
        return _classify(str(words[i]), shell, depth + 1)  # e.g. `iex "taskkill /IM x"`
    head = _head(words[i])
    args = [str(a) for a in words[i + 1 :]]
    if head in NAME_KILLERS:
        return f"`{head}` stops processes by name or pattern"
    if head in PS_KILL or (head == "kill" and shell == "ps"):
        return _check_ps_stop(args, piped)
    if head == "kill":
        return _check_bash_kill(args, piped)
    if head == "taskkill":
        return _check_taskkill(args)
    if head in NUMERIC_ONLY:
        return _check_numeric_only(args, piped)
    if head == "wmic" and re.search(r"\b(delete|terminate)\b", " ".join(args), re.I):
        return "wmic process delete/terminate"
    if head in SHELLS:
        inner_shell = SHELLS.get(head, shell)
        encoded = _decode_encoded(args, inner_shell == "ps")
        if encoded:
            reason = _classify(encoded, "ps", depth + 1)
            if reason:
                return reason
        inner = _inner_command(args, inner_shell)
        if inner:
            return _classify(inner, inner_shell, depth + 1)
    return None


def classify(command: str, tool_name: str = "Bash") -> str | None:
    """Return a short reason when the command stops processes other than by literal numeric PID, else None."""
    shell = "ps" if tool_name == "PowerShell" else "bash"
    try:
        return _classify(command, shell, 0)
    except Exception:
        # Fail closed for the guarded verbs only: any appearance of one blocks, everything else passes.
        return (
            "could not parse a command that mentions a process-stopping verb"
            if LOOSE_VERB.search(command)
            else None
        )


def _log(tool: str, command: str, reason: str) -> None:
    try:
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with LOG.open("a", encoding="utf-8") as fh:
            fh.write(
                json.dumps(
                    {
                        "ts": dt.datetime.now().isoformat(timespec="seconds"),
                        "tool": tool,
                        "reason": reason,
                        "command": command[:300],
                    }
                )
                + "\n"
            )
    except OSError:
        pass


def main() -> int:
    try:
        event = json.loads(sys.stdin.read())
    except ValueError:
        return 0
    tool = event.get("tool_name")
    if tool not in GUARDED_TOOLS:
        return 0
    command = (event.get("tool_input") or {}).get("command")
    if not isinstance(command, str):
        return 0
    reason = classify(command, tool)
    if not reason:
        return 0
    _log(tool, command, reason)
    sys.stderr.write(f"BLOCKED by process_guard: {reason}. {RULE} {HINT}\n")
    return 2


if __name__ == "__main__":
    sys.exit(main())
