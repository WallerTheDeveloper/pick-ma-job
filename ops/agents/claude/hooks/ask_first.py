"""Claude Code PreToolUse hook of the agent team: steps an agent must ask its human about.

    python3 ask_first.py <own folder>...

Reads the tool call as JSON on stdin. When the call is one of the steps below, it prints an "ask"
decision, and Claude Code opens a permission prompt, which the Telegram plugin sends to the
human, in auto mode too. Otherwise it prints nothing, and the permission rules and auto mode
decide.

It covers the steps of D-179 that a permission rule can't express, because they depend on the
arguments:
  - adding a package, unlike installing the ones the project already declares;
  - downloading a program, unlike reading from the web or saving a data file;
  - changing a file outside the agent's own folders and /tmp.
sudo, and editing or closing a pull request, are "ask" rules in agent-settings.json.

It is a checkpoint, not a security boundary: it reads commands as they are written and skips a
path it can't resolve, such as one that another command prints. The autoMode rules in agent-settings.json
name the same steps for auto mode's own check, which sees the calls this hook passes on.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import sys
from collections.abc import Iterator
from dataclasses import dataclass, field

HEREDOC = re.compile(r"<<-?[ \t]*(['\"]?)(\w+)\1([^\n]*)\n.*?^[ \t]*\2[ \t]*$", re.DOTALL | re.MULTILINE)
ASSIGNMENT = re.compile(r"^([A-Za-z_]\w*)\+?=(.*)$", re.DOTALL)
VARIABLE = re.compile(r"\$(?:(\w+)|\{(\w+)\})")
PROGRAM = re.compile(
    r"\.(sh|run|bin|exe|msi|deb|rpm|appimage|tar|tar\.\w+|tgz|txz|zip|whl|jar|dmg|pkg|so|node|vsix)$", re.IGNORECASE
)
PUNCTUATION = ";&|()<>\n"
KEYWORDS = {"if", "then", "elif", "else", "do", "while", "until", "time", "!", "{"}
SHELLS = {"sh", "bash", "zsh", "dash"}
INTERPRETERS = SHELLS | {"python", "python3", "node", "bun", "perl", "ruby"}
# Options that take the next word as their value, so that word is no package.
NODE_VALUES = {"--prefix", "-C", "--dir", "--cwd", "-w", "--workspace", "--registry", "--cache", "--omit", "--include"}
PIP_VALUES = {
    "-r", "--requirement", "--requirements", "-c", "--constraint", "--constraints", "-p", "--python", "-t", "--target",
    "--prefix", "--root", "-i", "--index-url", "--extra-index-url", "--default-index", "--index", "-f", "--find-links",
    "--cache-dir", "-e", "--editable",
}


@dataclass
class Command:
    """One simple command: its words, the files it redirects into, and where it runs."""

    words: list[str] = field(default_factory=list)
    writes: list[str] = field(default_factory=list)
    cwd: str | None = None
    piped_from: Command | None = None


def commands(text: str, cwd: str | None) -> Iterator[Command]:
    """Split shell text into simple commands. Raises ValueError when the quotes don't match."""
    text = HEREDOC.sub(lambda match: match.group(3), text.replace("\\\n", " "))
    lexer = shlex.shlex(text, posix=True, punctuation_chars=PUNCTUATION)
    lexer.whitespace = " \t\r"
    lexer.whitespace_split = True
    lexer.commenters = ""
    folders: list[str | None] = []
    variables: dict[str, str] = {}
    current = Command(cwd=cwd)
    redirect = False
    for token in lexer:
        if token.strip(PUNCTUATION):
            token = VARIABLE.sub(lambda match: variables.get(match[1] or match[2], match[0]), token)
            if assigned := ASSIGNMENT.match(token):
                # A value only the shell knows, such as "$(…)", keeps its "$", so resolve() skips it.
                variables[assigned[1]] = assigned[2]
            if redirect:
                current.writes.append(token)
            else:
                current.words.append(token)
            redirect = False
            continue
        redirect = ">" in token and "(" not in token
        if redirect or not token or set(token) <= {"<"}:
            # "2>file" splits into "2", ">", "file": the number is no word of the command.
            if redirect and current.words and current.words[-1] in ("1", "2"):
                current.words.pop()
            continue
        done = current
        yield done
        cwd = moved(done)
        for char in token:
            if char == "(":
                folders.append(cwd)
            elif char == ")" and folders:
                cwd = folders.pop()
        current = Command(cwd=cwd, piped_from=done if token.strip("\n") in ("|", "|&") else None)
    yield current


def moved(command: Command) -> str | None:
    """The folder after the command: a "cd" with a path that can be read changes it."""
    words = plain(command.words)
    if not words or words[0] not in ("cd", "pushd"):
        return command.cwd
    targets = [word for word in words[1:] if word != "--"]
    return resolve(targets[0] if targets else "~", command.cwd)


def plain(words: list[str]) -> list[str]:
    """The command without shell keywords, variable assignments and wrappers such as timeout."""
    words = list(words)
    while words:
        name = os.path.basename(words[0])
        if words[0] in KEYWORDS or ASSIGNMENT.match(words[0]) or name in ("nohup", "command", "builtin", "exec", "env"):
            words.pop(0)
        elif name in ("timeout", "nice", "stdbuf", "xargs", "sudo"):
            words.pop(0)
            while words and (words[0].startswith("-") or re.fullmatch(r"[0-9.]+[smhd]?", words[0])):
                words.pop(0)
        else:
            return [name, *words[1:]]
    return []


def positionals(words: list[str], with_value: set[str] = frozenset()) -> list[str]:  # type: ignore[assignment]
    found: list[str] = []
    skip = False
    for word in words:
        if skip:
            skip = False
        elif word in with_value:
            skip = True
        elif not word.startswith("-"):
            found.append(word)
    return found


def added_packages(words: list[str]) -> list[str]:
    """The packages the command adds, or [] when it installs only what the project declares."""
    name, rest = words[0], words[1:]
    if re.fullmatch(r"python[0-9.]*", name) and rest[:2] == ["-m", "pip"]:
        name, rest = "pip", rest[2:]
    if name == "uv" and rest[:1] == ["pip"]:
        name, rest = "pip", rest[1:]
    if name in ("npm", "pnpm", "yarn", "bun"):
        args = positionals(rest, NODE_VALUES)
        return args[1:] if args[:1] and args[0] in ("install", "i", "add") else []
    if re.fullmatch(r"pip[0-9.]*", name):
        args = positionals(rest, PIP_VALUES)
        # "pip install ." installs the project itself.
        return [arg for arg in args[1:] if not arg.startswith((".", "/"))] if args[:1] == ["install"] else []
    if name in ("uv", "pipx"):
        args = positionals(rest, PIP_VALUES)
        if name == "uv" and args[:2] == ["tool", "install"]:
            return args[2:]
        return args[1:] if args[:1] == ["add" if name == "uv" else "install"] else []
    return []


def downloaded_program(command: Command, words: list[str]) -> str | None:
    """What the command downloads, when that is a program or an archive rather than data."""
    if "playwright" in words and words[words.index("playwright") + 1 :][:1] == ["install"]:
        return "a browser for Playwright"
    source = command.piped_from
    fetch = plain(source.words) if source else []
    if fetch and fetch[0] in ("curl", "wget") and words[0] in INTERPRETERS | {"tar"}:
        # "curl … | python3 -c '…'" only reads what it fetched.
        if words[0] == "tar" or words[0] in SHELLS or not {"-c", "-e", "-m"} & set(words[1:]):
            return next((word for word in fetch if "://" in word), "code from the web")
    if words[0] not in ("curl", "wget"):
        return None
    urls = [word for word in words[1:] if "://" in word]
    saves = words[0] == "wget" or command.writes or any(
        re.match(r"^-[a-zA-Z]*[oO]$|^--output|^--remote-name", word) for word in words[1:]
    )
    if saves:
        for word in [*words[1:], *command.writes]:
            path = re.split(r"[?#]", word)[0]
            if PROGRAM.search(path) or "/releases/download/" in path:
                return urls[0] if urls else word
    return None


def changed_paths(command: Command, words: list[str]) -> list[str]:
    """The paths a common file command or a redirect changes."""
    paths = list(command.writes)
    name, rest = words[0], words[1:]
    args = positionals(rest)
    if name in ("cp", "install", "ln", "rsync"):
        paths += args[-1:]
    elif name in ("mv", "rm", "rmdir", "mkdir", "touch", "tee", "truncate", "shred", "unlink"):
        paths += args
    elif name in ("chmod", "chown"):
        paths += args[1:]
    elif name == "sed" and any(re.match(r"^-[a-zA-Z]*i|^--in-place", word) for word in rest):
        paths += args[-1:]
    return paths


def resolve(path: str, cwd: str | None) -> str | None:
    """The absolute path, or None when it depends on something only the shell knows."""
    home = os.path.expanduser("~")
    path = re.sub(r"^(~|\$HOME|\$\{HOME\})(?=/|$)", lambda _: home, path)
    if re.search(r"[$`]|^~", path) or (not path.startswith("/") and cwd is None):
        return None
    return os.path.realpath(os.path.join(cwd or "/", path))


def is_own(path: str, own: list[str]) -> bool:
    if path == "/dev" or path.startswith("/dev/"):
        return True
    if re.match(re.escape(os.path.realpath(os.path.expanduser("~/.claude/projects"))) + r"/[^/]+/memory(/|$)", path):
        return True
    return any(path == folder or path.startswith(folder.rstrip("/") + "/") for folder in own)


def question(tool: str, tool_input: dict, cwd: str | None, own: list[str]) -> str | None:
    """Why the human must decide on this tool call, or None."""
    own = [os.path.realpath(folder) for folder in (*own, "/tmp", os.environ.get("TMPDIR") or "/tmp")]
    if tool not in ("Bash", "Monitor"):
        path = tool_input.get("file_path") or tool_input.get("notebook_path")
        target = resolve(path, cwd) if isinstance(path, str) else None
        return None if target is None or is_own(target, own) else f"This changes a file outside the agent's folders: {target}"
    text = tool_input.get("command")
    if not isinstance(text, str):
        return None
    for command in commands(text, cwd):
        words = plain(command.words)
        if words:
            if packages := added_packages(words):
                return f"This adds a package: {' '.join(packages)}"
            if program := downloaded_program(command, words):
                return f"This downloads a program: {program}"
        for path in changed_paths(command, words or [""]):
            target = resolve(path, command.cwd)
            if target is not None and not is_own(target, own):
                return f"This changes a file outside the agent's folders: {target}"
    return None


def main(argv: list[str]) -> int:
    try:
        call = json.load(sys.stdin)
        reason = question(call.get("tool_name", ""), call.get("tool_input") or {}, call.get("cwd"), argv)
    except (ValueError, AttributeError):
        # Not a call or a command this can read: the permission rules and auto mode decide.
        return 0
    if reason is not None:
        json.dump(
            {
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "permissionDecision": "ask",
                    "permissionDecisionReason": reason[:500],
                }
            },
            sys.stdout,
        )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
