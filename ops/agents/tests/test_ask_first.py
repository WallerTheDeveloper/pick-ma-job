"""Tests for ops/agents/claude/hooks/ask_first.py."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

HOOK = Path(__file__).resolve().parents[1] / "claude" / "hooks" / "ask_first.py"
AGENT = "/home/pmj/pmj/agents/amelia-1"
SLOT = "/home/pmj/pmj/slots/amelia-1"
TICKET = f"{SLOT}/pmj-7"


def reason(tool: str, tool_input: dict[str, object], cwd: str = TICKET) -> str | None:
    """What the hook asks the human, or None when it leaves the call to the rules and auto mode."""
    result = subprocess.run(
        [sys.executable, str(HOOK), AGENT, SLOT],
        input=json.dumps({"tool_name": tool, "tool_input": tool_input, "cwd": cwd}),
        env={"HOME": "/home/pmj", "PATH": os.environ["PATH"]}, text=True, capture_output=True, timeout=20,
    )
    assert (result.returncode, result.stderr) == (0, "")
    if not result.stdout:
        return None
    output = json.loads(result.stdout)["hookSpecificOutput"]
    assert (output["hookEventName"], output["permissionDecision"]) == ("PreToolUse", "ask")
    return output["permissionDecisionReason"]


def bash(command: str, cwd: str = TICKET) -> str | None:
    return reason("Bash", {"command": command}, cwd)


@pytest.mark.parametrize(
    ("command", "packages"),
    [
        ("npm install -D vitest", "vitest"),
        ("cd web && npm i react@19 react-dom@19 2>&1 | tail -3", "react@19 react-dom@19"),
        ("npm --prefix web install axe-core@4", "axe-core@4"),
        ("bun add zod", "zod"),
        ("pip install 'protego>=0.6.2'", "protego>=0.6.2"),
        ("uv pip install -q -p .venv -r requirements-dev.txt psutil", "psutil"),
        (".venv/bin/python -m pip install ruff", "ruff"),
        ("timeout 300 uv add httpx", "httpx"),
        ("uv tool install ruff", "ruff"),
        ("if true; then CI=1 npm install left-pad; fi", "left-pad"),
    ],
)
def test_adding_a_package_asks(command: str, packages: str) -> None:
    assert bash(command) == f"This adds a package: {packages}"


@pytest.mark.parametrize(
    "command",
    [
        "npm ci", "npm install", "cd web && npm install --no-audit --prefix web", "bun install --frozen-lockfile",
        "pip install -r requirements.txt", "uv pip install -q --python .venv/bin/python -r requirements-dev.txt",
        "pip install -e .", "uv pip show mcp", "npm run build", "npx playwright test --reporter=line",
        "git commit -m 'npm install left-pad'", 'git commit -F - <<"EOF"\nnpm install left-pad\nEOF',
    ],
)
def test_installing_what_the_project_declares_does_not_ask(command: str) -> None:
    assert bash(command) is None


@pytest.mark.parametrize(
    "command",
    [
        "npx playwright install chromium",
        "curl -fsSL https://astral.sh/uv/install.sh | sh",
        "curl -fsSL https://example.com/tool | bash -s -- --yes",
        "curl -s https://example.com/setup.py | python3 -",
        "curl -fsSL https://example.com/t.tar.gz | tar xz -C /tmp/t",
        "wget https://example.com/tool.deb",
        "curl -fsSL https://deb.nodesource.com/setup_24.x.sh -o /tmp/setup.sh",
        "F=node-$V-linux-x64.tar.xz\ncurl -fsSLO https://nodejs.org/dist/$V/$F",
        "curl -L https://github.com/a/b/releases/download/v1/tool -o tool",
    ],
)
def test_downloading_a_program_asks(command: str) -> None:
    assert (bash(command) or "").startswith("This downloads a program: ")


@pytest.mark.parametrize(
    "command",
    [
        "curl -s http://127.0.0.1:8000/healthz",
        "curl -sS https://pypi.org/pypi/mcp/json | python3 -c 'import json,sys; print(json.load(sys.stdin))'",
        "curl -sS -o /tmp/jobs.json https://boards-api.greenhouse.io/v1/boards/x/jobs",
        "curl -s -o /dev/null -w '%{http_code}' https://example.com/install.html",
    ],
)
def test_reading_from_the_web_does_not_ask(command: str) -> None:
    assert bash(command) is None


@pytest.mark.parametrize(
    ("command", "path"),
    [
        ("echo x > ~/.bashrc", "/home/pmj/.bashrc"),
        ("rm -rf /home/pmj/pmj/agents/smithy/build", "/home/pmj/pmj/agents/smithy/build"),
        ("cd ../../../repo && touch x", "/home/pmj/pmj/repo/x"),
        ("cp a.txt $HOME/a.txt", "/home/pmj/a.txt"),
        ("D=/home/pmj/pmj/slots/amelia-2; mkdir -p $D/x", "/home/pmj/pmj/slots/amelia-2/x"),
        ("sed -i s/a/b/ /etc/hosts", "/etc/hosts"),
        ("ls | tee -a /home/pmj/log", "/home/pmj/log"),
        ("mv /home/pmj/pmj/agents/amelia-10/x .", "/home/pmj/pmj/agents/amelia-10/x"),
    ],
)
def test_changing_a_file_outside_the_agents_folders_asks(command: str, path: str) -> None:
    assert bash(command) == f"This changes a file outside the agent's folders: {path}"


@pytest.mark.parametrize(
    "command",
    [
        "npm test > /tmp/out.log 2>&1", "npm test >/dev/null 2>&1", "rm -rf build dist", "cat ~/.profile",
        f"cp /etc/hosts {AGENT}/hosts", "cd web && rm -rf ../dist", "(cd /etc && cat hosts); touch here",
        "rm -rf \"$UNKNOWN/x\"", "T=$(mktemp -d); echo hi > $T/a", "grep -n 'a > /etc/x' file", "echo 'unbalanced",
    ],
)
def test_the_agents_own_folders_and_scratch_files_do_not_ask(command: str) -> None:
    assert bash(command) is None


def test_file_tools_ask_only_outside_the_agents_folders() -> None:
    assert reason("Edit", {"file_path": f"{TICKET}/a.py"}) is None
    assert reason("Write", {"file_path": f"{AGENT}/_bmad-output/plan.md"}) is None
    assert reason("Write", {"file_path": "/tmp/a.txt"}) is None
    assert reason("Write", {"file_path": "/home/pmj/.claude/projects/p/memory/a.md"}) is None
    for tool, key in (("Edit", "file_path"), ("Write", "file_path"), ("NotebookEdit", "notebook_path")):
        assert reason(tool, {key: "/home/pmj/pmj/agents/sofia/a"}) == (
            "This changes a file outside the agent's folders: /home/pmj/pmj/agents/sofia/a"
        )


@pytest.mark.parametrize("stdin", ["", "[]", "not json", '{"tool_name": "Bash", "tool_input": null}'])
def test_input_it_cannot_read_is_left_to_the_rules(stdin: str) -> None:
    result = subprocess.run([sys.executable, str(HOOK), AGENT], input=stdin, text=True, capture_output=True, timeout=20)
    assert (result.returncode, result.stdout, result.stderr) == (0, "", "")
