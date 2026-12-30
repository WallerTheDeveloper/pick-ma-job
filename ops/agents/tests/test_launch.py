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
SKILLS = ["bmad", "bmad-agent-analyst", "bmad-agent-po", "bmad-agent-ux-designer", "bmad-agent-dev"]

# Not the caller's PATH: an agent session's PATH holds the live clone's ops/agents/github/bin.
SYSTEM_PATH = "/usr/local/bin:/usr/bin:/bin"

pytestmark = pytest.mark.skipif(
    shutil.which("tmux", path=SYSTEM_PATH) is None or shutil.which("git", path=SYSTEM_PATH) is None,
    reason="needs tmux and git",
)

FAKE_CLAUDE = """#!/usr/bin/env bash
if [[ "$1" == --version ]]; then cat "$FAKE_STATE/version" 2>/dev/null || echo "2.1.351 (Claude Code)"; exit 0; fi
if [[ "$1" == plugin && "$2" == list ]]; then cat "$FAKE_STATE/plugins" 2>/dev/null; exit 0; fi
if [[ "$1" == plugin && "$2" == install ]]; then echo "$3" >>"$FAKE_STATE/plugins"; exit 0; fi
# Like Claude Code 2.1.268 and later: `plugin disable --scope user --json`, which fails once it's off.
if [[ "$1" == plugin && "$2" == disable ]]; then
  [[ "$4 $5 $6" == "--scope user --json" ]] || { echo "unexpected: $*" >&2; exit 2; }
  [[ -e "$FAKE_STATE/old-claude" ]] && { echo "error: unknown option '--json'" >&2; exit 1; }
  if grep -qxF "$3" "$FAKE_STATE/user-disabled" 2>/dev/null; then
    echo '{"command":"disable","outcome":"failed","failureCode":"already_in_goal_state","alreadyInGoalState":true}'
    exit 1
  fi
  echo "$3" >>"$FAKE_STATE/user-disabled"
  echo '{"command":"disable","outcome":"ok"}'
  exit 0
fi
name="$(basename "$PWD")"
printf '%s\\n' "$@" >"$FAKE_STATE/args-$name"
printf '%s\\n' "$TELEGRAM_STATE_DIR" >"$FAKE_STATE/statedir-$name"
env >"$FAKE_STATE/env-$name"
# Like Claude Code: a trust question for an --add-dir folder that isn't trusted yet.
if [[ -e "$FAKE_STATE/untrusted-slots" && " $* " == *" --add-dir "* ]]; then
  echo "Adding a new directory:"
  echo "  $(printf '%s\\n' "$@" | grep -A1 -x -- --add-dir | tail -n 1)"
  echo " ❯ No, exit"
  echo "   Yes, add it"
  IFS= read -rsn1 key
  exit 1
fi
# Like Claude Code: a warning before a development channel loads, with Exit preselected here.
if [[ " $* " == *" --dangerously-load-development-channels "* ]]; then
  options=("I am using this for local development" "Exit")
  selected=1
  while true; do
    clear
    echo "WARNING: Loading development channels"
    echo "  server:pmj-events"
    cat "$FAKE_STATE/extra-channel" 2>/dev/null
    for i in 0 1; do
      if ((i == selected)); then echo " ❯ ${options[i]}"; else echo "   ${options[i]}"; fi
    done
    IFS= read -rsn1 key
    if [[ "$key" == $'\\e' ]]; then
      read -rsn2 key
      [[ "$key" == "[B" || "$key" == "OB" || "$key" == "[A" || "$key" == "OA" ]] && selected=$((1 - selected))
    elif [[ -z "$key" ]]; then
      break
    fi
  done
  echo "$selected" >"$FAKE_STATE/devchoice-$name"
  clear
  ((selected == 0)) || exit 1
fi
bash -c 'exec -a server.ts sleep 300' &
echo $! >"$TELEGRAM_STATE_DIR/bot.pid"
echo $! >>"$FAKE_STATE/pids"
# Like the prompt box: each line typed into the window, such as /clear.
while IFS= read -r line; do printf '%s\\n' "$line" >>"$FAKE_STATE/typed-$name"; done
wait
"""


# Like `bun app.ts register`: stores the App in --dir and prints its account. `bun app.ts token`
# prints a token. Any other use of bun does nothing.
FAKE_APP_BUN = """#!/usr/bin/env bash
[[ "$1" == app.ts ]] || exit 0
[[ -f app.ts ]] || { echo "not run from ops/agents/github" >&2; exit 1; }
printf '%s\\n' "$*" >>"$FAKE_STATE/bun-app"
if [[ "$2" == token ]]; then [[ -s "$4/app.json" ]] && echo ghs_test; exit; fi
[[ -e "$FAKE_STATE/bad-app" ]] && { echo "github app: refused" >&2; exit 1; }
mkdir -p "$4"
echo '{}' >"$4/app.json"
cp "$8" "$4/key.pem"
echo "pmj-app[bot] 4242 contents:write,pull_requests:write"
"""

FAKE_GH = """#!/usr/bin/env bash
printf 'token=%s args=%s\\n' "$GH_TOKEN" "$*"
"""

# The launcher's health checks, without the host's ports, where the live team may answer: a URL
# listed in $FAKE_STATE/healthy is up, any other refuses the connection.
FAKE_CURL = """#!/usr/bin/env bash
grep -qxF "${!#}" "$FAKE_STATE/healthy" 2>/dev/null || exit 7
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
    (bin_dir / "gh").write_text(FAKE_GH, encoding="utf-8")
    (bin_dir / "curl").write_text(FAKE_CURL, encoding="utf-8")
    (bin_dir / "bun").write_text(FAKE_APP_BUN, encoding="utf-8")
    (bin_dir / "uv").write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
    for tool in bin_dir.iterdir():
        tool.chmod(0o755)

    env = {
        "HOME": str(home),
        "PATH": f"{bin_dir}:{SYSTEM_PATH}",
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

    # The socket by its path: tmux falls back to /tmp, the live team's server, when it can't use TMUX_TMPDIR.
    socket = tmp_path / f"tmux-{os.getuid()}" / "default"
    subprocess.run(["tmux", "-S", str(socket), "kill-server"], env=env, capture_output=True)
    pids = state / "pids"
    if pids.exists():
        for pid in pids.read_text().split():
            try:
                os.kill(int(pid), signal.SIGTERM)
            except (ProcessLookupError, ValueError):
                pass


PLUGINS = ["telegram@claude-plugins-official", "figma@claude-plugins-official"]


def launch(world: dict[str, object], *args: str, stdin: str | None = None) -> str:
    return run(["bash", str(world["launch"]), *args], world["env"], stdin=stdin)  # type: ignore[arg-type]


def test_setup_token_start_status_stop(world: dict[str, object]) -> None:
    home: Path = world["home"]  # type: ignore[assignment]
    state: Path = world["state"]  # type: ignore[assignment]
    config = home / ".config" / "pmj-agents"

    out = launch(world, "setup", "--telegram-user-id", "412587349")
    assert "Setup done" in out
    assert (state / "plugins").read_text().split() == PLUGINS
    assert (config / "telegram-user-id").read_text().strip() == "412587349"
    assert (home / "pmj" / "agents" / "lead" / ".git").exists()
    assert oct((config).stat().st_mode & 0o777) == "0o700"

    # The plugins are off in user settings; each agent's --settings turns on the ones it gets.
    assert "Telegram plugin turned off outside agent sessions" in out
    assert "Figma plugin turned off outside agent sessions" in out
    assert (state / "user-disabled").read_text().split() == PLUGINS

    # A second setup doesn't reinstall the plugins, and finds them already off.
    out = launch(world, "setup")
    assert "Telegram plugin already installed" in out and "Figma plugin already installed" in out
    assert "turned off outside agent sessions" not in out
    assert (state / "plugins").read_text().split() == PLUGINS
    assert (state / "user-disabled").read_text().split() == PLUGINS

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
    settings = json.loads(Path(args[args.index("--settings") + 1]).read_text())
    assert settings["enabledPlugins"] == {"telegram@claude-plugins-official": True}
    assert settings["disableClaudeAiConnectors"] is True
    assert settings["awaySummaryEnabled"] is False
    assert settings["promptSuggestionEnabled"] is False
    assert settings["idleCompaction"] is False
    hook = str(world["repo"] / "ops/agents/claude/hooks/activity.sh")  # type: ignore[operator]
    assert settings["hooks"]["Stop"] == [{"hooks": [{"type": "command", "command": f"bash '{hook}' idle", "timeout": 10}]}]
    assert settings["hooks"]["PreToolUse"][0]["matcher"] == "*"
    # No first prompt: the session costs nothing until a message or an event arrives.
    assert args[-2] == "--append-system-prompt-file"
    assert args[args.index("--model") + 1] == "sonnet"
    env_lines = (state / "env-lead").read_text().splitlines()
    assert "PMJ_AGENT_NAME=lead" in env_lines
    assert f"PMJ_STATE_DIR={home / '.local/state/pmj-agents'}" in env_lines
    activity = (home / ".local/state/pmj-agents/activity/lead").read_text().split()
    assert activity[0] == "started" and activity[1].isdigit()
    rules = Path(args[args.index("--append-system-prompt-file") + 1]).read_text()
    assert "You are Lead" in rules and "412587349" in rules
    assert f"`{{project-root}}` is `{home / 'pmj' / 'agents' / 'lead'}`" in rules
    assert (state / "statedir-lead").read_text().strip() == str(token_dir)

    assert wait_for(lambda: "lead       running  up" in launch(world, "status"))
    status_line = next(line for line in launch(world, "status").splitlines() if line.startswith("lead "))
    assert "sonnet" in status_line and "started 0m" in status_line
    assert "already running" in launch(world, "start", "lead")
    assert launch(world, "state", "lead").strip() == "running"
    assert launch(world, "state", "mary").strip() == "none"
    assert "lead running" in launch(world, "state").splitlines()

    assert "lead: typed /clear" in launch(world, "clear", "lead")
    assert wait_for(lambda: (state / "typed-lead").exists())
    assert (state / "typed-lead").read_text() == "/clear\n"
    assert "mary: not running, nothing to clear" in launch(world, "clear", "mary")

    out = launch(world, "restart", "lead")
    assert "lead: stopped" in out and "lead: started" in out
    assert wait_for(lambda: "lead       running  up" in launch(world, "status"))

    assert "lead: stopped" in launch(world, "stop", "lead")
    assert "lead       none" in launch(world, "status")
    assert "stopped all agents" in launch(world, "stop")


def test_start_without_names_starts_only_the_dispatcher_and_all_starts_every_agent(world: dict[str, object]) -> None:
    home: Path = world["home"]  # type: ignore[assignment]
    launch(world, "setup", "--telegram-user-id", "1")
    launch(world, "set-token", "lead", stdin="123456:AAH-abc_def\n")

    out = launch(world, "start")
    assert "dispatcher: skipped, needs NOTION_TOKEN" in out and "set-github-app" in out
    assert "lead: started" not in out
    assert "lead       none" in launch(world, "status")

    out = launch(world, "start", "--all")
    assert "lead: started" in out
    assert "mary: skipped, no bot token" in out
    launch(world, "stop")


def test_an_old_claude_code_is_reported(world: dict[str, object]) -> None:
    state: Path = world["state"]  # type: ignore[assignment]
    launch(world, "setup", "--telegram-user-id", "1")
    (state / "version").write_text("2.1.300 (Claude Code)\n", encoding="utf-8")
    out = launch(world, "start")
    assert "Claude Code 2.1.300 is older than 2.1.345" in out
    (state / "version").write_text("2.1.400 (Claude Code)\n", encoding="utf-8")
    assert "is older than" not in launch(world, "start")


def test_setup_stops_when_the_plugin_cannot_be_turned_off(world: dict[str, object]) -> None:
    state: Path = world["state"]  # type: ignore[assignment]
    (state / "old-claude").write_text("", encoding="utf-8")
    result = subprocess.run(
        ["bash", str(world["launch"]), "setup", "--telegram-user-id", "1"],
        env=world["env"], text=True, capture_output=True,  # type: ignore[arg-type]
    )
    assert result.returncode == 1
    assert "could not turn off telegram@claude-plugins-official" in result.stderr
    assert "2.1.268" in result.stderr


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
    env = {"PATH": f"{bin_dir}:{SYSTEM_PATH}", "HOME": str(tmp_path), "PMJ_CONFIG_DIR": str(config)}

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
    launch(world, "set-token", "amelia-1", stdin="333:ccc\n")
    launch(world, "start", "sofia", "mary", "amelia-1")
    assert wait_for(lambda: all((state / f"args-{name}").exists() for name in ("sofia", "mary", "amelia-1")))

    # The roster's permission mode reaches the session (D-178).
    amelia = (state / "args-amelia-1").read_text().splitlines()
    assert amelia[amelia.index("--permission-mode") + 1] == "auto"
    assert json.loads(Path(amelia[amelia.index("--settings") + 1]).read_text())["permissions"]["defaultMode"] == "auto"

    sofia = (state / "args-sofia").read_text().splitlines()
    slot = home / "pmj" / "slots" / "sofia"
    assert sofia[sofia.index("--add-dir") + 1] == str(slot)
    assert sofia[sofia.index("--permission-mode") + 1] == "default"
    assert slot.is_dir() and oct(slot.stat().st_mode & 0o777) == "0o700"
    settings_file = Path(sofia[sofia.index("--settings") + 1])
    assert oct(settings_file.stat().st_mode & 0o777) == "0o600"
    perms = json.loads(settings_file.read_text())["permissions"]
    assert "Bash(git push -u origin HEAD)" in perms["allow"]
    assert f"Edit(/{slot}/**)" in perms["allow"]
    assert f"Edit(/{repo}/**)" in perms["deny"]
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


CHANNEL_SDK = Path("ops/agents/channel/node_modules/@modelcontextprotocol/sdk/package.json")
CLIENT_ID = "Iv23liABCdef"


def test_setup_creates_the_events_secret_and_the_credential_helper(world: dict[str, object]) -> None:
    home: Path = world["home"]  # type: ignore[assignment]
    repo: Path = world["repo"]  # type: ignore[assignment]
    env: dict[str, str] = world["env"]  # type: ignore[assignment]

    out = launch(world, "setup", "--telegram-user-id", "1")
    assert "pmj-events channel installed" in out
    assert "No GitHub App yet" in out
    secret = home / ".config/pmj-agents/events-secret"
    assert oct(secret.stat().st_mode & 0o777) == "0o600"
    value = secret.read_text().strip()
    assert len(value) == 64 and all(c in "0123456789abcdef" for c in value)

    # A second setup keeps the secret.
    launch(world, "setup")
    assert secret.read_text().strip() == value

    helpers = run(["git", "-C", str(repo), "config", "--get-all", "credential.https://github.com.helper"], env)
    assert helpers.splitlines() == ["", f"!bash '{repo}/ops/agents/github/git-credential.sh'"]


def test_agents_load_the_channel_and_the_launcher_answers_its_prompt(world: dict[str, object]) -> None:
    home: Path = world["home"]  # type: ignore[assignment]
    state: Path = world["state"]  # type: ignore[assignment]
    repo: Path = world["repo"]  # type: ignore[assignment]
    config = home / ".config" / "pmj-agents"

    launch(world, "setup", "--telegram-user-id", "1")
    launch(world, "set-token", "sofia", stdin="111:aaa\n")
    launch(world, "set-token", "lead", stdin="222:bbb\n")

    # Without the channel installed, agents start without it and say so.
    out = launch(world, "start", "lead")
    assert "lead: starting without pmj-events" in out
    assert wait_for(lambda: (state / "args-lead").exists())
    assert "--dangerously-load-development-channels" not in (state / "args-lead").read_text().splitlines()
    launch(world, "stop")
    (state / "args-lead").unlink()

    sdk = repo / CHANNEL_SDK
    sdk.parent.mkdir(parents=True)
    sdk.write_text("{}", encoding="utf-8")
    (config / ".env").write_text("NOTION_TOKEN=ntn_test\n", encoding="utf-8")
    server = repo / NOTION_SERVER
    server.parent.mkdir(parents=True)
    server.write_text("", encoding="utf-8")

    out = launch(world, "start", "sofia", "lead")
    assert "sofia: confirmed the development channels prompt for pmj-events" in out
    assert "lead: confirmed the development channels prompt for pmj-events" in out
    assert (state / "devchoice-sofia").read_text().strip() == "0"
    assert wait_for(lambda: (state / "args-sofia").exists() and (state / "args-lead").exists())

    args = (state / "args-sofia").read_text().splitlines()
    i = args.index("--dangerously-load-development-channels")
    assert args[i + 1 : i + 3] == ["server:pmj-events", "--settings"]
    mcp = json.loads(Path(args[args.index("--mcp-config") + 1]).read_text())
    bun = shutil.which("bun", path=world["env"]["PATH"])  # type: ignore[index]
    assert mcp["mcpServers"]["pmj-events"] == {
        "command": bun,
        "args": [str(repo / "ops/agents/channel/src/server.ts")],
        "env": {
            "PMJ_AGENT_NAME": "sofia",
            "PMJ_EVENTS_PORT": "8806",
            "PMJ_EVENTS_SECRET_FILE": str(config / "events-secret"),
            "PMJ_DISPATCHER_URL": "http://127.0.0.1:8790/agent-message",
        },
    }
    assert set(mcp["mcpServers"]) == {"notion", "pmj-events"}
    secret = (config / "events-secret").read_text().strip()
    assert secret not in Path(args[args.index("--mcp-config") + 1]).read_text()

    lead = (state / "args-lead").read_text().splitlines()
    lead_mcp = json.loads(Path(lead[lead.index("--mcp-config") + 1]).read_text())
    assert set(lead_mcp["mcpServers"]) == {"pmj-events"}
    assert lead_mcp["mcpServers"]["pmj-events"]["env"]["PMJ_EVENTS_PORT"] == "8801"

    # Workflow agents get the gh wrapper first on PATH; the token is never in their environment.
    sofia_env = (state / "env-sofia").read_text()
    assert f"PATH={repo}/ops/agents/github/bin:" in sofia_env
    assert "PMJ_GH=" in sofia_env and "GH_TOKEN" not in sofia_env
    assert "ops/agents/github/bin" not in (state / "env-lead").read_text()

    status = launch(world, "status")
    assert "AGENT      WINDOW   BOT   TOKEN  NOTION FIGMA  EVENTS" in status
    assert "sofia      running  up    yes    on     -      down" in status
    assert "mary       none     down  no     on     -      down" in status
    assert "sally      none     down  no     on     on     down" in status
    assert "dispatcher none     down" in status


def test_only_figma_agents_load_the_figma_plugin(world: dict[str, object]) -> None:
    state: Path = world["state"]  # type: ignore[assignment]
    launch(world, "setup", "--telegram-user-id", "1")
    launch(world, "set-token", "sally", stdin="333:ccc\n")
    launch(world, "set-token", "lead", stdin="222:bbb\n")

    out = launch(world, "start", "sally", "lead")
    assert "starting without Figma tools" not in out
    assert wait_for(lambda: (state / "args-sally").exists() and (state / "args-lead").exists())
    sally = (state / "args-sally").read_text().splitlines()
    settings = json.loads(Path(sally[sally.index("--settings") + 1]).read_text())
    assert settings["enabledPlugins"] == {plugin: True for plugin in PLUGINS}
    assert "mcp__plugin_figma_figma__use_figma" in settings["permissions"]["allow"]
    assert "mcp__plugin_figma_figma__generate_image" in settings["permissions"]["deny"]
    rules = Path(sally[sally.index("--append-system-prompt-file") + 1]).read_text()
    assert "wLBrzLE4RAuWs35l4D788a" in rules
    lead = (state / "args-lead").read_text().splitlines()
    lead_settings = json.loads(Path(lead[lead.index("--settings") + 1]).read_text())
    assert lead_settings["enabledPlugins"] == {"telegram@claude-plugins-official": True}
    assert not [rule for rule in lead_settings["permissions"]["allow"] if "figma" in rule]
    assert "## Figma" not in Path(lead[lead.index("--append-system-prompt-file") + 1]).read_text()
    status = launch(world, "status")
    assert "sally      running  up    yes    off    on" in status
    assert "lead       running  up    yes    -      -" in status

    # Without the plugin installed, Sally starts without Figma tools and says so.
    launch(world, "stop")
    (state / "plugins").write_text("telegram@claude-plugins-official\n", encoding="utf-8")
    assert "sally: starting without Figma tools (run launch.sh setup)" in launch(world, "start", "sally")
    assert "sally      running  up    yes    off    off" in launch(world, "status")


def test_a_prompt_naming_other_channels_is_left_to_the_human(world: dict[str, object]) -> None:
    state: Path = world["state"]  # type: ignore[assignment]
    repo: Path = world["repo"]  # type: ignore[assignment]
    launch(world, "setup", "--telegram-user-id", "1")
    launch(world, "set-token", "lead", stdin="222:bbb\n")
    sdk = repo / CHANNEL_SDK
    sdk.parent.mkdir(parents=True)
    sdk.write_text("{}", encoding="utf-8")
    (state / "extra-channel").write_text("  plugin:evil@somewhere\n", encoding="utf-8")

    out = launch(world, "start", "lead")
    assert "lead: the development channels prompt names other channels" in out
    assert not (state / "devchoice-lead").exists()


def test_the_dispatcher_runs_in_its_own_window_and_restarts(world: dict[str, object]) -> None:
    home: Path = world["home"]  # type: ignore[assignment]
    launch(world, "setup", "--telegram-user-id", "1")
    config = home / ".config" / "pmj-agents"

    out = launch(world, "start", "dispatcher")
    assert "dispatcher: skipped, needs NOTION_TOKEN" in out and "set-github-app" in out

    (config / ".env").write_text("NOTION_TOKEN=ntn_test\n", encoding="utf-8")
    assert "dispatcher: skipped" in launch(world, "start", "dispatcher")
    app = config / "github-app"
    app.mkdir()
    (app / "app.json").write_text("{}", encoding="utf-8")
    (app / "key.pem").write_text("KEY", encoding="utf-8")
    out = launch(world, "start", "dispatcher")
    assert "dispatcher: started" in out
    script = (config / "run" / "dispatcher.sh").read_text()
    assert "bun src/main.ts" in script and "PMJ_ROSTER=" in script
    assert "ntn_test" not in script
    # The fake bun exits at once, so the loop logs the exit and waits to restart.
    log = home / ".local/state/pmj-agents/dispatcher.log"
    assert wait_for(lambda: log.exists() and "pmj-dispatcher exited with 0" in log.read_text())
    assert "dispatcher running  down" in launch(world, "status")
    state: Path = world["state"]  # type: ignore[assignment]
    (state / "healthy").write_text("http://127.0.0.1:8790/health\n", encoding="utf-8")
    assert "dispatcher running  up" in launch(world, "status")
    assert "already running" in launch(world, "start", "dispatcher")
    assert "dispatcher: stopped" in launch(world, "stop", "dispatcher")


def test_set_github_app_stores_it_and_sets_the_commit_author(world: dict[str, object], tmp_path: Path) -> None:
    home: Path = world["home"]  # type: ignore[assignment]
    state: Path = world["state"]  # type: ignore[assignment]
    repo: Path = world["repo"]  # type: ignore[assignment]
    env: dict[str, str] = world["env"]  # type: ignore[assignment]
    launch(world, "setup", "--telegram-user-id", "1")
    run(["git", "-C", str(repo), "remote", "set-url", "origin", "https://github.com/Owner/pick-ma-job.git"], env)
    config = home / ".config/pmj-agents"
    env_file = config / ".env"
    env_file.write_text("NOTION_TOKEN=ntn_test\nGH_TOKEN=ghp_old\n", encoding="utf-8")
    env_file.chmod(0o600)
    key = tmp_path / "my app.private-key.pem"
    key.write_text("KEY", encoding="utf-8")

    out = launch(world, "set-github-app", CLIENT_ID, str(key))
    app = config / "github-app"
    assert (state / "bun-app").read_text().splitlines() == [
        f"app.ts register --dir {app} --app {CLIENT_ID} --key {key} --repo Owner/pick-ma-job"
    ]
    assert "Stored the GitHub App pmj-app[bot]" in out and "contents:write,pull_requests:write" in out
    assert f"Delete {key}" in out and "KEY" not in out
    assert run(["git", "-C", str(repo), "config", "user.name"], env).strip() == "pmj-app[bot]"
    assert run(["git", "-C", str(repo), "config", "user.email"], env).strip() == "4242+pmj-app[bot]@users.noreply.github.com"

    # The old machine account's token is gone; the other secrets stay.
    assert "Removed the old GH_TOKEN" in out and "ghp_old" not in out
    assert env_file.read_text() == "NOTION_TOKEN=ntn_test\n"
    assert oct(env_file.stat().st_mode & 0o777) == "0o600"


@pytest.mark.parametrize(
    "case, message",
    [
        ("client id", "does not look like a GitHub App's client ID"),
        ("key", "cannot read the private key"),
        ("remote", "set an https://github.com/ remote"),
        ("refused", "the GitHub App was not stored"),
    ],
)
def test_set_github_app_refuses(world: dict[str, object], tmp_path: Path, case: str, message: str) -> None:
    repo: Path = world["repo"]  # type: ignore[assignment]
    env: dict[str, str] = world["env"]  # type: ignore[assignment]
    launch(world, "setup", "--telegram-user-id", "1")
    if case != "remote":
        run(["git", "-C", str(repo), "remote", "set-url", "origin", "https://github.com/Owner/pick-ma-job"], env)
    if case == "refused":
        (world["state"] / "bad-app").touch()  # type: ignore[operator]
    key = tmp_path / "key.pem"
    if case != "key":
        key.write_text("KEY", encoding="utf-8")
    client_id = "not an id" if case == "client id" else CLIENT_ID
    result = subprocess.run(
        ["bash", str(world["launch"]), "set-github-app", client_id, str(key)], env=env, text=True, capture_output=True
    )
    assert result.returncode == 1
    assert message in result.stderr
    name = subprocess.run(["git", "-C", str(repo), "config", "--local", "user.name"], env=env, capture_output=True)
    assert name.returncode == 1  # not set


@pytest.fixture
def app_env(tmp_path: Path) -> dict[str, str]:
    """A fake bun and gh, and a config folder without a GitHub App."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name, text in (("bun", FAKE_APP_BUN), ("real-gh", FAKE_GH)):
        (bin_dir / name).write_text(text, encoding="utf-8")
        (bin_dir / name).chmod(0o755)
    return {
        "PATH": f"{bin_dir}:{SYSTEM_PATH}", "HOME": str(tmp_path), "PMJ_CONFIG_DIR": str(tmp_path),
        "FAKE_STATE": str(tmp_path), "PMJ_GH": str(bin_dir / "real-gh"),
    }


def store_app(tmp_path: Path) -> None:
    (tmp_path / "github-app").mkdir()
    (tmp_path / "github-app" / "app.json").write_text("{}", encoding="utf-8")


def test_git_credential_helper_answers_only_github_https(tmp_path: Path, app_env: dict[str, str]) -> None:
    helper = AGENTS_DIR / "github" / "git-credential.sh"

    def ask(action: str, request: str) -> str:
        return run(["bash", str(helper), action], app_env, stdin=request)

    assert ask("get", "protocol=https\nhost=github.com\n\n") == ""
    store_app(tmp_path)
    assert ask("get", "protocol=https\nhost=github.com\n\n") == "username=x-access-token\npassword=ghs_test\n"
    assert ask("get", "protocol=https\nhost=gitlab.com\n\n") == ""
    assert ask("get", "protocol=http\nhost=github.com\n\n") == ""
    assert ask("store", "protocol=https\nhost=github.com\npassword=x\n\n") == ""


def test_gh_wrapper_passes_the_token_to_the_real_gh_only(tmp_path: Path, app_env: dict[str, str]) -> None:
    wrapper = AGENTS_DIR / "github" / "bin" / "gh"

    def gh(env: dict[str, str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(["bash", str(wrapper), "pr", "view", "3"], env=env, text=True, capture_output=True)

    result = gh({**app_env, "PMJ_GH": ""})
    assert result.returncode == 1 and "PMJ_GH" in result.stderr
    result = gh(app_env)
    assert result.returncode == 1 and "no GitHub App token" in result.stderr
    store_app(tmp_path)
    assert gh(app_env).stdout == "token=ghs_test args=pr view 3\n"


def test_an_untrusted_slot_folder_is_reported_not_answered(world: dict[str, object]) -> None:
    home: Path = world["home"]  # type: ignore[assignment]
    state: Path = world["state"]  # type: ignore[assignment]
    repo: Path = world["repo"]  # type: ignore[assignment]
    launch(world, "setup", "--telegram-user-id", "1")
    slots = home / "pmj" / "slots"
    assert slots.is_dir() and oct(slots.stat().st_mode & 0o777) == "0o700"
    launch(world, "set-token", "sofia", stdin="111:aaa\n")
    sdk = repo / CHANNEL_SDK
    sdk.parent.mkdir(parents=True)
    sdk.write_text("{}", encoding="utf-8")
    (state / "untrusted-slots").write_text("", encoding="utf-8")

    out = launch(world, "start", "sofia")
    assert f"sofia: Claude Code asks whether to trust {slots}/sofia" in out
    assert "launch.sh restart sofia" in out
    assert not (state / "devchoice-sofia").exists()
