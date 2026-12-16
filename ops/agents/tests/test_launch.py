"""End-to-end test of ops/agents/launch.sh with a fake `claude`, in a private tmux server."""

from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

AGENTS_DIR = Path(__file__).resolve().parents[1]
SKILLS = ["bmad", "bmad-agent-analyst"]

pytestmark = pytest.mark.skipif(
    shutil.which("tmux") is None or shutil.which("git") is None,
    reason="needs tmux and git",
)

FAKE_CLAUDE = """#!/usr/bin/env bash
if [[ "$1" == plugin && "$2" == list ]]; then cat "$FAKE_STATE/plugins" 2>/dev/null; exit 0; fi
if [[ "$1" == plugin && "$2" == install ]]; then echo "$3" >>"$FAKE_STATE/plugins"; exit 0; fi
name="$(basename "$PWD")"
printf '%s\\n' "$@" >"$FAKE_STATE/args-$name"
printf '%s\\n' "$TELEGRAM_STATE_DIR" >"$FAKE_STATE/statedir-$name"
bash -c 'exec -a server.ts sleep 300' &
echo $! >"$TELEGRAM_STATE_DIR/bot.pid"
echo $! >>"$FAKE_STATE/pids"
wait
"""


def run(cmd: list[str], env: dict[str, str], cwd: Path | None = None, stdin: str | None = None) -> str:
    result = subprocess.run(
        cmd, env=env, cwd=cwd, input=stdin, text=True, capture_output=True, timeout=60
    )
    assert result.returncode == 0, f"{cmd} failed:\n{result.stdout}\n{result.stderr}"
    return result.stdout


def wait_for(predicate, seconds: float = 10.0) -> bool:  # type: ignore[no-untyped-def]
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.1)
    return False


@pytest.fixture
def world(tmp_path: Path) -> Iterator[dict[str, object]]:
    home = tmp_path / "home"
    bin_dir = tmp_path / "bin"
    state = tmp_path / "fake"
    for folder in (home, bin_dir, state):
        folder.mkdir()

    (bin_dir / "claude").write_text(FAKE_CLAUDE, encoding="utf-8")
    for tool in ("bun", "uv"):
        (bin_dir / tool).write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
    for tool in bin_dir.iterdir():
        tool.chmod(0o755)

    env = {
        "HOME": str(home),
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "TMUX_TMPDIR": str(tmp_path),
        "FAKE_STATE": str(state),
        "PMJ_TMUX_SESSION": "pmj-test",
        "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
        "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid",
    }

    # An "origin" whose master holds the launcher and two of the roster's skills.
    seed = tmp_path / "seed"
    shutil.copytree(AGENTS_DIR, seed / "ops" / "agents", ignore=shutil.ignore_patterns("__pycache__"))
    for skill in SKILLS:
        (seed / ".claude" / "skills" / skill).mkdir(parents=True)
        (seed / ".claude" / "skills" / skill / "SKILL.md").write_text("---\n---\n", encoding="utf-8")
    origin = tmp_path / "origin.git"
    run(["git", "init", "-q", "--bare", "-b", "master", str(origin)], env)
    run(["git", "init", "-q", "-b", "master"], env, cwd=seed)
    run(["git", "add", "."], env, cwd=seed)
    run(["git", "commit", "-q", "-m", "seed"], env, cwd=seed)
    run(["git", "push", "-q", str(origin), "master"], env, cwd=seed)

    repo = home / "pmj" / "repo"
    run(["git", "clone", "-q", str(origin), str(repo)], env)

    world = {"env": env, "home": home, "state": state, "launch": str(repo / "ops/agents/launch.sh")}
    yield world

    subprocess.run(["tmux", "kill-server"], env=env, capture_output=True)
    pids = state / "pids"
    if pids.exists():
        for pid in pids.read_text().split():
            try:
                os.kill(int(pid), signal.SIGTERM)
            except (ProcessLookupError, ValueError):
                pass


def launch(world: dict[str, object], *args: str, stdin: str | None = None) -> str:
    return run(["bash", str(world["launch"]), *args], world["env"], stdin=stdin)  # type: ignore[arg-type]


def test_setup_token_start_status_stop(world: dict[str, object]) -> None:
    home: Path = world["home"]  # type: ignore[assignment]
    state: Path = world["state"]  # type: ignore[assignment]
    config = home / ".config" / "pmj-agents"

    out = launch(world, "setup", "--telegram-user-id", "412587349")
    assert "Setup done" in out
    assert (state / "plugins").read_text().strip() == "telegram@claude-plugins-official"
    assert (config / "telegram-user-id").read_text().strip() == "412587349"
    assert (home / "pmj" / "agents" / "lead" / ".git").exists()
    assert oct((config).stat().st_mode & 0o777) == "0o700"

    # A second setup doesn't reinstall the plugin.
    assert "already installed" in launch(world, "setup")

    launch(world, "set-token", "lead", stdin="123456:AAH-abc_def\n")
    token_dir = config / "telegram" / "lead"
    assert (token_dir / ".env").read_text() == "TELEGRAM_BOT_TOKEN=123456:AAH-abc_def\n"
    assert oct((token_dir / ".env").stat().st_mode & 0o777) == "0o600"
    access = json.loads((token_dir / "access.json").read_text())
    assert access["dmPolicy"] == "allowlist"
    assert access["allowFrom"] == ["412587349"]

    launch(world, "set-token", "john", stdin="999:zzz\n")

    out = launch(world, "start", "lead", "mary", "john")
    assert "lead: started" in out
    assert "mary: skipped, no bot token" in out
    assert "john: skipped, skill 'bmad-agent-pm' is not installed" in out

    assert wait_for(lambda: (state / "args-lead").exists())
    args = (state / "args-lead").read_text().splitlines()
    assert args[:2] == ["--name", "pmj-lead"]
    assert args[args.index("--permission-mode") + 1] == "default"
    assert "--channels" in args and "plugin:telegram@claude-plugins-official" in args
    assert args[-1].startswith("Start now")
    rules = Path(args[args.index("--append-system-prompt-file") + 1]).read_text()
    assert "You are Lead" in rules and "412587349" in rules
    assert f"`{{project-root}}` is `{home / 'pmj' / 'agents' / 'lead'}`" in rules
    assert (state / "statedir-lead").read_text().strip() == str(token_dir)

    assert wait_for(lambda: "lead       running  up" in launch(world, "status"))
    assert "already running" in launch(world, "start", "lead")

    out = launch(world, "restart", "lead")
    assert "lead: stopped" in out and "lead: started" in out
    assert wait_for(lambda: "lead       running  up" in launch(world, "status"))

    assert "lead: stopped" in launch(world, "stop", "lead")
    assert "lead       none" in launch(world, "status")
    assert "stopped all agents" in launch(world, "stop")


def test_set_token_refuses_garbage(world: dict[str, object]) -> None:
    launch(world, "setup", "--telegram-user-id", "1")
    result = subprocess.run(
        ["bash", str(world["launch"]), "set-token", "lead"],
        env=world["env"], input="not a token\n", text=True, capture_output=True,  # type: ignore[arg-type]
    )
    assert result.returncode == 1
    assert "does not look like a bot token" in result.stderr


def test_restart_passes_hold_to_start_only(world: dict[str, object]) -> None:
    launch(world, "setup", "--telegram-user-id", "1")
    env = dict(world["env"])  # type: ignore[arg-type]
    proc = subprocess.Popen(
        ["bash", str(world["launch"]), "restart", "--hold", "lead"],
        env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    try:
        # --hold ends in `sleep infinity`, so the process stays up instead of failing.
        time.sleep(2)
        assert proc.poll() is None, proc.communicate()
    finally:
        proc.terminate()
        proc.wait(timeout=10)


def test_unknown_agent_is_refused(world: dict[str, object]) -> None:
    launch(world, "setup", "--telegram-user-id", "1")
    result = subprocess.run(
        ["bash", str(world["launch"]), "start", "nobody"],
        env=world["env"], text=True, capture_output=True,  # type: ignore[arg-type]
    )
    assert result.returncode == 1
    assert "no agent named 'nobody'" in result.stderr
