"""Tests for ops/agents/lib/roster.py."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

AGENTS_DIR = Path(__file__).resolve().parents[1]
ROSTER_FILE = AGENTS_DIR / "agents.toml"
TEMPLATE_FILE = AGENTS_DIR / "prompts" / "team-rules.md"
CLAUDE_DIR = AGENTS_DIR / "claude"

_spec = importlib.util.spec_from_file_location("pmj_roster", AGENTS_DIR / "lib" / "roster.py")
assert _spec is not None and _spec.loader is not None
roster = importlib.util.module_from_spec(_spec)
sys.modules["pmj_roster"] = roster
_spec.loader.exec_module(roster)


def write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "agents.toml"
    path.write_text(text, encoding="utf-8")
    return path


def test_repo_roster_has_the_agreed_team() -> None:
    agents = roster.load_roster(ROSTER_FILE)
    assert [a.name for a in agents] == [
        "lead", "mary", "john", "sally", "winston", "sofia",
        "amelia-1", "amelia-2", "amelia-3", "murat", "smithy",
    ]
    skills = {a.name: a.skill for a in agents}
    assert skills["lead"] == "bmad"
    assert skills["sofia"] == "bmad-agent-po"
    assert skills["amelia-1"] == skills["amelia-2"] == skills["amelia-3"] == "bmad-agent-dev"
    assert skills["murat"] == "bmad-tea"
    assert skills["smithy"] == "bmad-toolsmith"
    # Every agent but the lead reads Decisions and Knowledge in Notion (D-144).
    assert [a.name for a in agents if not a.notion] == ["lead"]
    # Opus for the developers, the architect and the toolsmith, Sonnet for the rest (thread decisions, 2026-12-17).
    assert {a.name for a in agents if a.model == "opus"} == {"winston", "amelia-1", "amelia-2", "amelia-3", "smithy"}
    assert {a.name for a in agents if a.model == "sonnet"} == {"lead", "mary", "john", "sally", "sofia", "murat"}
    # Every agent runs in auto mode (D-178).
    assert {a.permission_mode for a in agents} == {"auto"}
    # Only the designer works in Figma (D-147).
    assert [a.name for a in agents if a.figma] == ["sally"]


@pytest.mark.parametrize("model", ["sonnet", "opus", "claude-sonnet-5-5", "claude-opus-5-5[1m]"])
def test_model_accepts_aliases_and_model_ids(tmp_path: Path, model: str) -> None:
    entry = f'[[agent]]\nname = "a"\ndisplay = "A"\nskill = "bmad"\nrole = "r"\nmodel = "{model}"\n'
    assert roster.load_roster(write(tmp_path, entry))[0].model == model


@pytest.mark.parametrize("model", ["", "gpt-5", "sonnet --dangerously-skip-permissions", "claude-", "1"])
def test_bad_models_are_refused(tmp_path: Path, model: str) -> None:
    entry = f'[[agent]]\nname = "a"\ndisplay = "A"\nskill = "bmad"\nrole = "r"\nmodel = "{model}"\n'
    with pytest.raises(roster.RosterError, match="'model'"):
        roster.load_roster(write(tmp_path, entry))


def test_permission_mode_defaults_to_default_and_takes_only_known_modes(tmp_path: Path) -> None:
    entry = '[[agent]]\nname = "a"\ndisplay = "A"\nskill = "bmad"\nrole = "r"\n'
    assert roster.load_roster(write(tmp_path, entry))[0].permission_mode == "default"
    assert roster.load_roster(write(tmp_path, entry + 'permission_mode = "auto"\n'))[0].permission_mode == "auto"
    for bad in ('"bypassPermissions"', '"auto --dangerously-skip-permissions"', "true", '""'):
        with pytest.raises(roster.RosterError, match="'permission_mode' must be one of default, auto"):
            roster.load_roster(write(tmp_path, entry + f"permission_mode = {bad}\n"))


@pytest.mark.parametrize("line, mode", [("", "default"), ('permission_mode = "auto"\n', "auto")])
def test_permission_mode_reaches_the_launcher_and_the_settings(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], line: str, mode: str
) -> None:
    path = write(tmp_path, '[[agent]]\nname = "a"\ndisplay = "A"\nskill = "bmad"\nrole = "r"\n' + line)
    assert roster.main(["list", str(path)]) == 0
    assert capsys.readouterr().out.splitlines()[0].split("\t")[9] == mode
    settings = roster.merged_settings(CLAUDE_DIR, roster.load_roster(path)[0], "/home/pmj/pmj/agents/a", "/home/pmj/pmj/slots/a")
    assert settings["permissions"]["defaultMode"] == mode


def test_notion_flag_defaults_to_false_and_must_be_a_boolean(tmp_path: Path) -> None:
    entry = '[[agent]]\nname = "a"\ndisplay = "A"\nskill = "bmad"\nrole = "r"\n'
    assert roster.load_roster(write(tmp_path, entry))[0].notion is False
    assert roster.load_roster(write(tmp_path, entry + "notion = true\n"))[0].notion is True
    with pytest.raises(roster.RosterError, match="'notion' must be true or false"):
        roster.load_roster(write(tmp_path, entry + 'notion = "yes"\n'))


def test_figma_flag_defaults_to_false_and_must_be_a_boolean(tmp_path: Path) -> None:
    entry = '[[agent]]\nname = "a"\ndisplay = "A"\nskill = "bmad"\nrole = "r"\n'
    assert roster.load_roster(write(tmp_path, entry))[0].figma is False
    assert roster.load_roster(write(tmp_path, entry + "figma = true\n"))[0].figma is True
    with pytest.raises(roster.RosterError, match="'figma' must be true or false"):
        roster.load_roster(write(tmp_path, entry + "figma = 1\n"))


def test_duplicate_names_are_refused(tmp_path: Path) -> None:
    entry = '[[agent]]\nname = "a"\ndisplay = "A"\nskill = "s"\nrole = "r"\n'
    with pytest.raises(roster.RosterError, match="twice"):
        roster.load_roster(write(tmp_path, entry + entry))


@pytest.mark.parametrize("name", ["Lead", "a b", "../x", "-x", ""])
def test_bad_names_are_refused(tmp_path: Path, name: str) -> None:
    text = f'[[agent]]\nname = "{name}"\ndisplay = "A"\nskill = "s"\nrole = "r"\n'
    with pytest.raises(roster.RosterError):
        roster.load_roster(write(tmp_path, text))


def test_missing_field_is_refused(tmp_path: Path) -> None:
    text = '[[agent]]\nname = "a"\ndisplay = "A"\nskill = "s"\n'
    with pytest.raises(roster.RosterError, match="role"):
        roster.load_roster(write(tmp_path, text))


def test_unknown_key_is_refused(tmp_path: Path) -> None:
    text = '[[agent]]\nname = "a"\ndisplay = "A"\nskill = "s"\nrole = "r"\nbot = "1"\n'
    with pytest.raises(roster.RosterError, match="unknown keys"):
        roster.load_roster(write(tmp_path, text))


@pytest.mark.parametrize("port, message", [('"8801"', "must be a number"), ("80", "must be a number"), ("true", "must be a number")])
def test_bad_ports_are_refused(tmp_path: Path, port: str, message: str) -> None:
    text = f'[[agent]]\nname = "a"\ndisplay = "A"\nskill = "s"\nrole = "r"\nport = {port}\n'
    with pytest.raises(roster.RosterError, match=message):
        roster.load_roster(write(tmp_path, text))


def test_duplicate_ports_are_refused(tmp_path: Path) -> None:
    entry = '[[agent]]\nname = "{n}"\ndisplay = "A"\nskill = "s"\nrole = "r"\nport = 9000\n'
    with pytest.raises(roster.RosterError, match="port 9000 appears twice"):
        roster.load_roster(write(tmp_path, entry.format(n="a") + entry.format(n="b")))


def test_repo_roster_ports_are_unique_and_set() -> None:
    ports = [a.port for a in roster.load_roster(ROSTER_FILE)]
    assert None not in ports and len(set(ports)) == 11


def test_tab_in_value_is_refused(tmp_path: Path) -> None:
    text = '[[agent]]\nname = "a"\ndisplay = "A\\tB"\nskill = "s"\nrole = "r"\n'
    with pytest.raises(roster.RosterError, match="tabs"):
        roster.load_roster(write(tmp_path, text))


def render_cli(name: str, capsys: pytest.CaptureFixture[str]) -> str:
    assert roster.main([
        "render", str(ROSTER_FILE), name, str(TEMPLATE_FILE), "--chat-id", "412587349",
        "--project-root", f"/home/pmj/pmj/agents/{name}/", "--slot-dir", f"/home/pmj/pmj/slots/{name}",
    ]) == 0
    return capsys.readouterr().out


def test_render_fills_every_placeholder(capsys: pytest.CaptureFixture[str]) -> None:
    text = render_cli("sofia", capsys)
    assert "{{" not in text
    assert "You are Sofia" in text
    assert "`bmad-agent-po`" in text
    assert "chat_id `412587349`" in text
    assert "`{project-root}` is `/home/pmj/pmj/agents/sofia`" in text
    assert "/home/pmj/pmj/agents/sofia/.claude/skills/bmad-agent-po" in text
    # Sofia is a workflow agent: she gets the workflow rules with her slot.
    assert "load the `pmj-ticket-workflow` skill" in text
    assert "under `/home/pmj/pmj/slots/sofia`" in text
    assert "You have no GitHub access" not in text


def test_render_gives_other_agents_the_readonly_rules(capsys: pytest.CaptureFixture[str]) -> None:
    text = render_cli("mary", capsys)
    assert "{{" not in text
    assert "You have no GitHub access" in text
    assert "pmj-ticket-workflow" not in text
    assert "## Figma" not in text


def test_render_adds_the_figma_rules_for_figma_agents(capsys: pytest.CaptureFixture[str]) -> None:
    text = render_cli("sally", capsys)
    assert "{{" not in text
    assert "You have no GitHub access" in text
    # After her role rules: the one file she may work in, edits once agreed, and scarce reads.
    assert text.index("## Your rules") < text.index("## Figma")
    assert "`wLBrzLE4RAuWs35l4D788a`" in text
    assert "without asking again (D-148)" in text
    assert "20 read calls a month" in text


def test_render_refuses_a_non_numeric_chat_id() -> None:
    agent = roster.Agent(name="a", display="A", skill="s", role="r")
    with pytest.raises(roster.RosterError, match="numeric"):
        roster.render("{{chat_id}}", agent, "12; rm -rf /", "/x", "/y")


def test_render_refuses_unknown_placeholders() -> None:
    agent = roster.Agent(name="a", display="A", skill="s", role="r")
    with pytest.raises(roster.RosterError, match="unknown placeholders"):
        roster.render("{{nope}}", agent, "1", "/x", "/y")


@pytest.mark.parametrize("root", ["relative/path", "/a\nb", '/a"b', "/a$b", "/a/*", "/a(b)"])
def test_render_refuses_a_bad_project_root_or_slot(root: str) -> None:
    agent = roster.Agent(name="a", display="A", skill="s", role="r")
    with pytest.raises(roster.RosterError, match="project root"):
        roster.render("{{project_root}}", agent, "1", root, "/y")
    with pytest.raises(roster.RosterError, match="slot dir"):
        roster.render("{{slot_dir}}", agent, "1", "/x", root)


def test_check_skills_names_missing_skills(tmp_path: Path) -> None:
    (tmp_path / "bmad").mkdir()
    (tmp_path / "bmad" / "SKILL.md").write_text("x", encoding="utf-8")
    agents = [
        roster.Agent(name="lead", display="Lead", skill="bmad", role="r"),
        roster.Agent(name="mary", display="Mary", skill="bmad-agent-analyst", role="r"),
    ]
    with pytest.raises(roster.RosterError, match="bmad-agent-analyst"):
        roster.check_skills(agents, tmp_path)


def test_list_output_is_tab_separated(capsys: pytest.CaptureFixture[str]) -> None:
    assert roster.main(["list", str(ROSTER_FILE)]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 11
    assert lines[0].split("\t")[:3] == ["lead", "Lead", "bmad"]
    assert lines[0].split("\t")[4:] == ["no", "no", "8801", "sonnet", "no", "auto"]
    assert [line.split("\t")[4] for line in lines].count("yes") == 10
    assert [line.split("\t")[0] for line in lines if line.split("\t")[5] == "yes"] == ["sofia", "amelia-1", "amelia-2", "amelia-3"]
    assert [line.split("\t")[0] for line in lines if line.split("\t")[8] == "yes"] == ["sally"]
    assert [line.split("\t")[0] for line in lines if line.split("\t")[9] != "auto"] == []


def test_dispatcher_port(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert roster.main(["dispatcher", str(ROSTER_FILE)]) == 0
    assert capsys.readouterr().out == "8790\n"
    agent = '[[agent]]\nname = "a"\ndisplay = "A"\nskill = "s"\nrole = "r"\nport = 9000\n'
    for table, message in (
        ("", "no \\[dispatcher\\]"),
        ("[dispatcher]\nport = 80\n", "must be a number"),
        ("[dispatcher]\nport = 9000\n", "also an agent's port"),
    ):
        with pytest.raises(roster.RosterError, match=message):
            roster.load_dispatcher_port(write(tmp_path, agent + table))


@pytest.mark.parametrize("name", ["dispatcher", "control"])
def test_launcher_window_names_are_reserved(tmp_path: Path, name: str) -> None:
    text = f'[[agent]]\nname = "{name}"\ndisplay = "A"\nskill = "s"\nrole = "r"\n'
    with pytest.raises(roster.RosterError, match="reserved"):
        roster.load_roster(write(tmp_path, text))


def test_repo_plans_map_each_plan_to_its_release_branch(capsys: pytest.CaptureFixture[str]) -> None:
    expected = {
        "v2.0.0-landing": "release/v2.0.0",
        "v2.0.0-prototype": "release/v2.0.0",
        "agent-test": "release/agent-test",
        "agent-team": "release/agent-team",
    }
    assert roster.load_plans(ROSTER_FILE) == expected
    assert roster.main(["plans", str(ROSTER_FILE)]) == 0
    assert capsys.readouterr().out == "".join(f"{plan}\t{branch}\n" for plan, branch in expected.items())


@pytest.mark.parametrize(
    "table, message",
    [
        ('[plans]\n"v2" = "master"\n', "branch must be release/<name>"),
        ('[plans]\n"v2" = "versions/v2"\n', "branch must be release/<name>"),
        ('[plans]\n"v2" = 3\n', "branch must be release/<name>"),
        ('[plans]\n"bad plan" = "release/x"\n', "plan name"),
        ('plans = "x"\n', "must be a table"),
    ],
)
def test_bad_plans_are_refused(tmp_path: Path, table: str, message: str) -> None:
    with pytest.raises(roster.RosterError, match=message):
        roster.load_plans(write(tmp_path, table))


def settings_for(name: str) -> dict:
    agent = roster.find_agent(roster.load_roster(ROSTER_FILE), name)
    return roster.merged_settings(
        CLAUDE_DIR, agent, f"/home/pmj/pmj/agents/{name}", f"/home/pmj/pmj/slots/{name}"
    )["permissions"]


def test_workflow_agents_may_push_and_edit_only_their_own_folders() -> None:
    perms = settings_for("amelia-1")
    assert perms["defaultMode"] == "auto"
    assert "Bash(git push -u origin HEAD)" in perms["allow"]
    assert "Bash(gh pr create *)" in perms["allow"]
    assert "mcp__notion__API-patch-page" in perms["allow"]
    assert "Edit(//home/pmj/pmj/agents/amelia-1/**)" in perms["allow"]
    assert "Edit(//home/pmj/pmj/slots/amelia-1/**)" in perms["allow"]
    for rule in ("Bash(git push --force*)", "Bash(gh pr merge*)", "Bash(git checkout*)",
                 "Read(~/.config/pmj-agents/**)", "mcp__notion__API-delete-a-block"):
        assert rule in perms["deny"]
    # Nothing that would block the workflow itself is denied.
    for rule in ("Bash(git push*)", "Bash(gh *)", "Bash(git merge*)", "Bash(git switch*)"):
        assert rule not in perms["deny"]


def test_no_agent_may_edit_the_launcher_clone(capsys: pytest.CaptureFixture[str]) -> None:
    for name in ("amelia-1", "john"):
        agent = roster.find_agent(roster.load_roster(ROSTER_FILE), name)
        perms = roster.merged_settings(
            CLAUDE_DIR, agent, f"/home/pmj/pmj/agents/{name}", f"/home/pmj/pmj/slots/{name}", "/home/pmj/pmj/repo/"
        )["permissions"]
        assert "Edit(//home/pmj/pmj/repo/**)" in perms["deny"]
    assert roster.main([
        "settings", str(ROSTER_FILE), "sofia", "--claude-dir", str(CLAUDE_DIR),
        "--project-root", "/home/pmj/pmj/agents/sofia", "--slot-dir", "/home/pmj/pmj/slots/sofia",
        "--repo-dir", "/home/pmj/pmj/repo",
    ]) == 0
    assert "Edit(//home/pmj/pmj/repo/**)" in capsys.readouterr().out
    with pytest.raises(roster.RosterError):
        roster.merged_settings(CLAUDE_DIR, agent, "/a", "/b", "relative/repo")


def test_other_agents_keep_the_step_1_rules() -> None:
    perms = settings_for("john")
    for rule in ("Bash(git push*)", "Bash(gh *)", "Bash(git merge*)", "Bash(git switch*)", "Bash(git reset*)"):
        assert rule in perms["deny"]
    assert not [rule for rule in perms["allow"] if rule.startswith("Edit(")]
    assert "Bash(git push -u origin HEAD)" not in perms["allow"]
    assert "mcp__notion__API-patch-page" not in perms["allow"]


def test_every_agent_asks_first_and_never_stops_processes_by_name() -> None:
    for name in ("amelia-1", "amelia-2", "john", "sally"):
        perms = settings_for(name)
        for rule in ("Bash(sudo *)", "Bash(gh pr edit *)", "Bash(gh pr close *)", "Bash(gh api * -f*)"):
            assert rule in perms["ask"]
        for rule in ("Bash(pkill *)", "Bash(killall *)", "Bash(gh pr merge*)", "Bash(git push --force*)"):
            assert rule in perms["deny"]
        # A deny or allow rule for the same step would decide before the human is asked.
        assert not set(perms["ask"]) & set(perms["deny"] + perms["allow"])
    # In auto mode, a read-only agent's changes in Notion must still ask.
    assert "mcp__notion__API-patch-page" in settings_for("john")["ask"]
    assert "mcp__notion__API-patch-page" not in settings_for("amelia-1")["ask"]


def test_auto_mode_keeps_claude_codes_own_rules_and_knows_the_agents_folders() -> None:
    agents = roster.load_roster(ROSTER_FILE)
    rules = roster.merged_settings(CLAUDE_DIR, roster.find_agent(agents, "amelia-1"), "/w/amelia-1", "/s/amelia-1")["autoMode"]
    assert set(rules) == {"environment", "allow", "soft_deny", "hard_deny"}
    # Without "$defaults", a list replaces Claude Code's built-in rules.
    assert all(entries[0] == "$defaults" for entries in rules.values())
    assert rules["environment"][-1] == "This agent's own folders: /w/amelia-1 and /s/amelia-1."
    rules = roster.merged_settings(CLAUDE_DIR, roster.find_agent(agents, "john"), "/w/john", "/s/john")["autoMode"]
    assert rules["environment"][-1] == "This agent's own folders: /w/john."


def test_settings_files_are_valid_json_with_known_keys() -> None:
    import json

    session_keys = {
        "enabledPlugins", "disableClaudeAiConnectors", "enableArtifact",
        "syncClaudeAiPlugins", "syncClaudeAiSkills",
        "awaySummaryEnabled", "promptSuggestionEnabled", "idleCompaction", "autoMode",
    }
    extra_keys = {"agent-settings.json": session_keys, "figma.json": {"enabledPlugins"}}
    for name in ("agent-settings.json", "role-readonly.json", "role-workflow.json", "figma.json"):
        data = json.loads((CLAUDE_DIR / name).read_text(encoding="utf-8"))
        assert set(data) == {"permissions"} | extra_keys.get(name, set())
        assert set(data["permissions"]) <= {"allow", "ask", "deny"}


def test_agent_sessions_load_only_the_launchers_plugin_and_servers() -> None:
    import re

    launcher = (CLAUDE_DIR.parent / "launch.sh").read_text(encoding="utf-8")
    plugin = re.search(r'^PLUGIN="([^"]+)"$', launcher, re.MULTILINE)
    assert plugin is not None
    for name in ("amelia-1", "john"):
        agent = roster.find_agent(roster.load_roster(ROSTER_FILE), name)
        settings = roster.merged_settings(
            CLAUDE_DIR, agent, f"/home/pmj/pmj/agents/{name}", f"/home/pmj/pmj/slots/{name}"
        )
        # The launcher turns the plugin off in user settings, so this is where agents get it.
        assert settings["enabledPlugins"] == {plugin.group(1): True}
        # Nothing from the human's claude.ai account loads in an agent session.
        assert settings["disableClaudeAiConnectors"] is True
        assert settings["enableArtifact"] is False
        assert settings["syncClaudeAiPlugins"] is False
        assert settings["syncClaudeAiSkills"] is False
    # Figma's plugin loads only for agents with figma = true.
    figma = re.search(r'^FIGMA_PLUGIN="([^"]+)"$', launcher, re.MULTILINE)
    assert figma is not None
    sally = roster.find_agent(roster.load_roster(ROSTER_FILE), "sally")
    settings = roster.merged_settings(CLAUDE_DIR, sally, "/home/pmj/pmj/agents/sally", "/home/pmj/pmj/slots/sally")
    assert settings["enabledPlugins"] == {plugin.group(1): True, figma.group(1): True}


def test_figma_agents_edit_without_prompts_but_spend_no_credits() -> None:
    perms = settings_for("sally")
    figma = "mcp__plugin_figma_figma__"
    # Reads and edits run without a prompt once the human agreed in Telegram (D-148).
    for tool in ("get_metadata", "get_screenshot", "use_figma", "save_file_version"):
        assert figma + tool in perms["allow"]
    # No wildcard: a tool Figma adds later isn't allowed by itself.
    assert not [rule for rule in perms["allow"] if rule.startswith(figma) and "*" in rule]
    # Tools that spend Figma AI credits or Weave credits are denied.
    for tool in ("generate_image", "generate_vector_illustration", "weave_run_tool", "weave_run_model"):
        assert figma + tool in perms["deny"]
    # Sally keeps her read-only role rules.
    assert "Bash(git push*)" in perms["deny"]
    assert not [rule for rule in settings_for("john")["allow"] if rule.startswith(figma)]


def test_no_agent_may_read_claude_codes_credentials() -> None:
    # The Figma sign-in is stored there with the Claude login (mcpOAuth in ~/.claude/.credentials.json).
    for name in ("sally", "amelia-1", "john"):
        deny = settings_for(name)["deny"]
        assert "Read(~/.claude/.credentials.json)" in deny
        assert "Edit(~/.claude/.credentials.json)" in deny


def test_background_features_that_spend_tokens_are_off() -> None:
    import json

    data = json.loads((CLAUDE_DIR / "agent-settings.json").read_text(encoding="utf-8"))
    assert data["awaySummaryEnabled"] is False
    assert data["promptSuggestionEnabled"] is False
    assert data["idleCompaction"] is False


def test_activity_hooks_cover_every_turn_start_and_end(capsys: pytest.CaptureFixture[str]) -> None:
    import json

    agent = roster.find_agent(roster.load_roster(ROSTER_FILE), "mary")
    settings = roster.merged_settings(CLAUDE_DIR, agent, "/p", "/s", hooks_dir="/r/ops/agents/claude/hooks")
    commands = {event: entries[0]["hooks"][0]["command"] for event, entries in settings["hooks"].items()}
    script = "bash '/r/ops/agents/claude/hooks/activity.sh'"
    assert commands == {
        "SessionStart": f"{script} start",
        "UserPromptSubmit": f"{script} busy",
        "PreToolUse": f"{script} busy",
        "Stop": f"{script} idle",
        "StopFailure": f"{script} idle",
        "Interrupt": f"{script} idle",
    }
    assert settings["hooks"]["PreToolUse"][0]["matcher"] == "*"
    assert settings["hooks"]["PreToolUse"][1] == {
        "matcher": "Bash|Edit|Write|NotebookEdit",
        "hooks": [{"type": "command", "command": "python3 /r/ops/agents/claude/hooks/ask_first.py /p", "timeout": 10}],
    }
    assert "hooks" not in roster.merged_settings(CLAUDE_DIR, agent, "/p", "/s")
    with pytest.raises(roster.RosterError):
        roster.merged_settings(CLAUDE_DIR, agent, "/p", "/s", hooks_dir="/it's")
    assert roster.main([
        "settings", str(ROSTER_FILE), "mary", "--claude-dir", str(CLAUDE_DIR), "--project-root", "/p",
        "--slot-dir", "/s", "--hooks-dir", "/r/hooks",
    ]) == 0
    assert set(json.loads(capsys.readouterr().out)["hooks"]) == set(commands)


HOOK = CLAUDE_DIR / "hooks" / "activity.sh"


def run_hook(tmp_path: Path, state: str, stdin: str = "{}", name: str = "mary") -> str | None:
    import subprocess

    env = {"PATH": "/usr/bin:/bin", "HOME": str(tmp_path), "PMJ_AGENT_NAME": name, "PMJ_STATE_DIR": str(tmp_path / "st")}
    result = subprocess.run(["bash", str(HOOK), state], env=env, input=stdin, text=True, capture_output=True, timeout=10)
    assert result.returncode == 0 and result.stdout == "" and result.stderr == ""
    path = tmp_path / "st" / "activity" / name
    return path.read_text() if path.exists() else None


def test_activity_hook_writes_the_state_and_prints_nothing(tmp_path: Path) -> None:
    line = run_hook(tmp_path, "busy")
    assert line is not None and line.split()[0] == "busy" and line.split()[1].isdigit()
    assert oct((tmp_path / "st" / "activity").stat().st_mode & 0o777) == "0o700"
    assert run_hook(tmp_path, "idle").split()[0] == "idle"  # type: ignore[union-attr]
    assert run_hook(tmp_path, "start", '{"hook_event_name":"SessionStart","source":"clear"}').split()[0] == "cleared"  # type: ignore[union-attr]
    assert run_hook(tmp_path, "start", '{"source": "startup"}').split()[0] == "started"  # type: ignore[union-attr]
    # A compaction or a resume isn't a fresh context: the last state stays.
    assert run_hook(tmp_path, "start", '{"source":"compact"}').split()[0] == "started"  # type: ignore[union-attr]
    assert run_hook(tmp_path, "bogus").split()[0] == "started"  # type: ignore[union-attr]


def test_activity_hook_ignores_a_bad_agent_name(tmp_path: Path) -> None:
    assert run_hook(tmp_path, "busy", name="../evil") is None
    assert not (tmp_path / "st").exists()
