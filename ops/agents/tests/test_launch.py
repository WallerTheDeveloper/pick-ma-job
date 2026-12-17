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
SKILLS = ["bmad", "bmad-agent-analyst", "bmad-agent-po"]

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
    shutil.copytree(
        AGENTS_DIR, seed / "ops" / "agents", ignore=shutil.ignore_patterns("__pycache__", "node_modules")
    )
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

    world = {
        "env": env, "home": home, "state": state, "repo": repo,
        "launch": str(repo / "ops/agents/launch.sh"),
    }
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


NOTION_SERVER = Path("ops/agents/notion-mcp/node_modules/@notionhq/notion-mcp-server/bin/cli.mjs")


def test_notion_tools_only_for_flagged_agents_with_a_token(world: dict[str, object]) -> None:
    home: Path = world["home"]  # type: ignore[assignment]
    state: Path = world["state"]  # type: ignore[assignment]
    repo: Path = world["repo"]  # type: ignore[assignment]
    config = home / ".config" / "pmj-agents"

    launch(world, "setup", "--telegram-user-id", "412587349")
    launch(world, "set-token", "sofia", stdin="111:aaa\n")
    launch(world, "set-token", "lead", stdin="222:bbb\n")

    # No token yet: sofia starts without the Notion tools and says why.
    out = launch(world, "start", "sofia")
    assert "sofia: starting without Notion tools" in out
    assert wait_for(lambda: (state / "args-sofia").exists())
    assert "--mcp-config" not in (state / "args-sofia").read_text().splitlines()
    assert "sofia      running  up    yes    off" in launch(world, "status")
    launch(world, "stop")
    (state / "args-sofia").unlink()

    # With the token and the server installed, sofia gets them and lead (notion = false) doesn't.
    (config / ".env").write_text("OTHER=1\nNOTION_TOKEN=ntn_test\n", encoding="utf-8")
    server = repo / NOTION_SERVER
    server.parent.mkdir(parents=True)
    server.write_text("", encoding="utf-8")
    out = launch(world, "start", "sofia", "lead")
    assert "without Notion" not in out
    assert wait_for(lambda: (state / "args-sofia").exists() and (state / "args-lead").exists())

    args = (state / "args-sofia").read_text().splitlines()
    mcp_file = Path(args[args.index("--mcp-config") + 1])
    assert args[args.index("--mcp-config") + 2] == "--append-system-prompt-file"
    assert oct(mcp_file.stat().st_mode & 0o777) == "0o600"
    mcp = json.loads(mcp_file.read_text())
    assert mcp == {
        "mcpServers": {
            "notion": {
                "command": "bash",
                "args": [str(repo / "ops/agents/notion-mcp/run.sh")],
                "env": {"PMJ_CONFIG_DIR": str(config)},
            }
        }
    }
    assert "ntn_test" not in mcp_file.read_text()
    assert "--mcp-config" not in (state / "args-lead").read_text().splitlines()

    status = launch(world, "status")
    assert "sofia      running  up    yes    on" in status
    assert "lead       running  up    yes    -" in status


FAKE_BUN = """#!/usr/bin/env bash
printf 'token=%s\\n' "$NOTION_TOKEN"
printf 'arg=%s\\n' "$@"
"""


def test_notion_wrapper_reads_the_token_from_the_secrets_file(tmp_path: Path) -> None:
    wrapper_dir = tmp_path / "notion-mcp"
    wrapper_dir.mkdir()
    shutil.copy(AGENTS_DIR / "notion-mcp" / "run.sh", wrapper_dir / "run.sh")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "bun").write_text(FAKE_BUN, encoding="utf-8")
    (bin_dir / "bun").chmod(0o755)
    config = tmp_path / "config"
    config.mkdir()
    env = {"PATH": f"{bin_dir}:{os.environ['PATH']}", "HOME": str(tmp_path), "PMJ_CONFIG_DIR": str(config)}

    def wrapper() -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["bash", str(wrapper_dir / "run.sh")], env=env, text=True, capture_output=True, timeout=30
        )

    result = wrapper()
    assert result.returncode == 1
    assert result.stdout == ""
    assert "no NOTION_TOKEN" in result.stderr

    (config / ".env").write_text("TELEGRAM_BOT_TOKEN=x\nNOTION_TOKEN=ntn_abc\n", encoding="utf-8")
    result = wrapper()
    assert result.returncode == 1
    assert result.stdout == ""
    assert "launch.sh setup" in result.stderr

    server = wrapper_dir / "node_modules" / "@notionhq" / "notion-mcp-server" / "bin" / "cli.mjs"
    server.parent.mkdir(parents=True)
    server.write_text("", encoding="utf-8")
    result = wrapper()
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == ["token=ntn_abc", f"arg={server}"]


def test_workflow_agents_get_their_role_settings_slot_and_hook(world: dict[str, object]) -> None:
    home: Path = world["home"]  # type: ignore[assignment]
    state: Path = world["state"]  # type: ignore[assignment]
    repo: Path = world["repo"]  # type: ignore[assignment]
    env: dict[str, str] = world["env"]  # type: ignore[assignment]

    launch(world, "setup", "--telegram-user-id", "412587349")
    hooks_path = run(["git", "-C", str(repo), "config", "core.hooksPath"], env).strip()
    assert hooks_path == str(repo / "ops/agents/hooks")
    # Agent worktrees share the clone's config, so they get the hook too.
    worktree_hooks = run(["git", "-C", str(home / "pmj/agents/lead"), "config", "core.hooksPath"], env)
    assert worktree_hooks.strip() == hooks_path

    launch(world, "set-token", "sofia", stdin="111:aaa\n")
    launch(world, "set-token", "mary", stdin="222:bbb\n")
    launch(world, "start", "sofia", "mary")
    assert wait_for(lambda: (state / "args-sofia").exists() and (state / "args-mary").exists())

    sofia = (state / "args-sofia").read_text().splitlines()
    slot = home / "pmj" / "slots" / "sofia"
    assert sofia[sofia.index("--add-dir") + 1] == str(slot)
    assert slot.is_dir() and oct(slot.stat().st_mode & 0o777) == "0o700"
    settings_file = Path(sofia[sofia.index("--settings") + 1])
    assert oct(settings_file.stat().st_mode & 0o777) == "0o600"
    perms = json.loads(settings_file.read_text())["permissions"]
    assert "Bash(git push -u origin HEAD)" in perms["allow"]
    assert f"Edit(/{slot}/**)" in perms["allow"]
    rules = Path(sofia[sofia.index("--append-system-prompt-file") + 1]).read_text()
    assert "pmj-ticket-workflow" in rules and str(slot) in rules

    mary = (state / "args-mary").read_text().splitlines()
    assert "--add-dir" not in mary
    perms = json.loads(Path(mary[mary.index("--settings") + 1]).read_text())["permissions"]
    assert "Bash(git push*)" in perms["deny"]
    assert "You have no GitHub access" in Path(mary[mary.index("--append-system-prompt-file") + 1]).read_text()


def test_a_worktree_on_its_own_pushed_branch_stays_there(world: dict[str, object]) -> None:
    home: Path = world["home"]  # type: ignore[assignment]
    env: dict[str, str] = world["env"]  # type: ignore[assignment]
    launch(world, "setup", "--telegram-user-id", "1")
    wt = home / "pmj" / "agents" / "sofia"

    # Sofia's plan branch exists on origin: setup leaves her on it.
    run(["git", "-C", str(wt), "switch", "-q", "-c", "agent/plan-landing"], env)
    run(["git", "-C", str(wt), "commit", "-q", "--allow-empty", "-m", "plan"], env)
    run(["git", "-C", str(wt), "-c", "core.hooksPath=/dev/null", "push", "-q", "origin", "HEAD"], env)
    assert "sofia: worktree stays on its branch agent/plan-landing" in launch(world, "setup")
    assert run(["git", "-C", str(wt), "branch", "--show-current"], env).strip() == "agent/plan-landing"

    # Once the branch is deleted on GitHub (after its PR is merged), the next run goes back to master.
    run(["git", "-C", str(wt), "-c", "core.hooksPath=/dev/null", "push", "-q", "origin", ":agent/plan-landing"], env)
    launch(world, "setup")
    assert run(["git", "-C", str(wt), "branch", "--show-current"], env).strip() == ""
