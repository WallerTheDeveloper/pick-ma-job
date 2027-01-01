"""Read the agent roster (ops/agents/agents.toml) for launch.sh.

Commands:
  list <roster> [--skills-dir DIR]
      One line per agent: name, display, skill, role, notion and github
      ("yes" or "no"), port and model ("-" when unset), figma ("yes" or "no")
      and permission mode ("default" or "auto"), separated by tabs.
      With --skills-dir, fail if an agent's skill folder is missing there.
  plans <roster>
      One line per plan: plan name and its release branch, separated by a tab.
  render <roster> <name> <template> --chat-id ID --project-root DIR --slot-dir DIR
      Print the template with {{rules}} replaced by rules-workflow.md (github
      agents) or rules-readonly.md (the others) from the template's folder, followed
      by rules-figma.md for figma agents, then
      {{name}}, {{display}}, {{skill}}, {{role}}, {{chat_id}}, {{project_root}}
      and {{slot_dir}} filled in for that agent.
  settings <roster> <name> --claude-dir DIR --project-root DIR --slot-dir DIR
           [--repo-dir DIR] [--hooks-dir DIR]
      Print the agent's Claude Code settings: agent-settings.json merged with
      role-workflow.json (github agents, plus Edit in their folder and slot) or
      role-readonly.json, and with figma.json for figma agents, all from
      --claude-dir, with the agent's permission mode and its own folders. With
      --hooks-dir, add the hooks that record when the session is busy or idle
      (claude/hooks/activity.sh) and that open a permission prompt for the steps
      the human decides on (claude/hooks/ask_first.py).

Exits 1 with a message on stderr when the roster is invalid.
"""

from __future__ import annotations

import argparse
import json
import re
import shlex
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path

NAME_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")
CHAT_ID_PATTERN = re.compile(r"^[0-9]{1,20}$")
FIELDS = ("name", "display", "skill", "role")
FLAGS = ("notion", "github", "figma")
OPTIONAL_INTS = ("port",)
OPTIONAL_STRINGS = ("model", "permission_mode")
# A Claude Code model alias, or a full model id such as claude-sonnet-5-5, optionally with [1m].
MODEL_PATTERN = re.compile(r"^(opus|sonnet|haiku|fable|opusplan|claude-[a-z0-9]+(-[a-z0-9]+)*)(\[1m\])?$")
# "auto": Claude Code's safety check decides on what no permission rule covers. "default": the human does.
PERMISSION_MODES = ("default", "auto")
# Claude Code hook events that claude/hooks/activity.sh records, and the state each one writes.
# A turn ends with Stop, StopFailure (an API error) or Interrupt.
ACTIVITY_HOOKS = (
    ("SessionStart", None, "start"),
    ("UserPromptSubmit", None, "busy"),
    ("PreToolUse", "*", "busy"),
    ("Stop", None, "idle"),
    ("StopFailure", None, "idle"),
    ("Interrupt", None, "idle"),
)
# tmux window names the launcher uses itself.
RESERVED_NAMES = ("control", "dispatcher")
PLAN_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
RELEASE_PATTERN = re.compile(r"^release/[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


class RosterError(Exception):
    """The roster file or a lookup in it is invalid."""


@dataclass(frozen=True)
class Agent:
    name: str
    display: str
    skill: str
    role: str
    notion: bool = False
    github: bool = False
    figma: bool = False
    port: int | None = None
    model: str | None = None
    permission_mode: str = "default"


def load_roster(path: Path) -> list[Agent]:
    """Parse and validate the roster. Raises RosterError on any problem."""
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise RosterError(f"cannot read roster {path}: {exc}") from exc

    entries = data.get("agent")
    if not isinstance(entries, list) or not entries:
        raise RosterError("roster has no [[agent]] entries")

    agents: list[Agent] = []
    seen: set[str] = set()
    ports: set[int] = set()
    for index, entry in enumerate(entries, start=1):
        if not isinstance(entry, dict):
            raise RosterError(f"agent #{index} is not a table")
        values: dict[str, str] = {}
        for field in FIELDS:
            value = entry.get(field)
            if not isinstance(value, str) or not value.strip():
                raise RosterError(f"agent #{index}: '{field}' must be a non-empty string")
            if "\t" in value or "\n" in value or "\r" in value:
                raise RosterError(f"agent #{index}: '{field}' must not contain tabs or line breaks")
            values[field] = value.strip()
        unknown = set(entry) - set(FIELDS) - set(FLAGS) - set(OPTIONAL_INTS) - set(OPTIONAL_STRINGS)
        if unknown:
            raise RosterError(f"agent #{index}: unknown keys {sorted(unknown)}")
        flags: dict[str, bool] = {}
        for flag in FLAGS:
            value = entry.get(flag, False)
            if not isinstance(value, bool):
                raise RosterError(f"agent #{index}: '{flag}' must be true or false")
            flags[flag] = value
        if not NAME_PATTERN.match(values["name"]):
            raise RosterError(
                f"agent #{index}: name '{values['name']}' must be lowercase letters, digits and '-'"
            )
        if not NAME_PATTERN.match(values["skill"]):
            raise RosterError(f"agent #{index}: skill '{values['skill']}' is not a valid skill name")
        if values["name"] in RESERVED_NAMES:
            raise RosterError(f"agent #{index}: the name '{values['name']}' is reserved for the launcher")
        if values["name"] in seen:
            raise RosterError(f"agent name '{values['name']}' appears twice")
        seen.add(values["name"])
        port = entry.get("port")
        if port is not None and (isinstance(port, bool) or not isinstance(port, int) or not 1024 <= port <= 65535):
            raise RosterError(f"agent #{index}: 'port' must be a number from 1024 to 65535")
        if port is not None and port in ports:
            raise RosterError(f"port {port} appears twice")
        if port is not None:
            ports.add(port)
        model = entry.get("model")
        if model is not None and (not isinstance(model, str) or not MODEL_PATTERN.match(model)):
            raise RosterError(
                f"agent #{index}: 'model' must be a model alias such as \"sonnet\" or a model id such as \"claude-sonnet-5-5\""
            )
        mode = entry.get("permission_mode", "default")
        if mode not in PERMISSION_MODES:
            raise RosterError(f"agent #{index}: 'permission_mode' must be one of {', '.join(PERMISSION_MODES)}")
        agents.append(Agent(**values, **flags, port=port, model=model, permission_mode=mode))
    return agents


def load_plans(path: Path) -> dict[str, str]:
    """The [plans] table: plan name -> release branch. Raises RosterError on any problem."""
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise RosterError(f"cannot read roster {path}: {exc}") from exc
    plans = data.get("plans", {})
    if not isinstance(plans, dict):
        raise RosterError("[plans] must be a table of plan name = release branch")
    for plan, branch in plans.items():
        if not PLAN_PATTERN.match(plan):
            raise RosterError(f"plan name '{plan}' must be letters, digits, '.', '_' and '-'")
        if not isinstance(branch, str) or not RELEASE_PATTERN.match(branch):
            raise RosterError(f"plan '{plan}': branch must be release/<name>, not {branch!r}")
    return dict(plans)


def load_dispatcher_port(path: Path) -> int:
    """[dispatcher] port: the dispatcher's HTTP port on 127.0.0.1. Raises RosterError on any problem."""
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise RosterError(f"cannot read roster {path}: {exc}") from exc
    section = data.get("dispatcher")
    if not isinstance(section, dict):
        raise RosterError("roster has no [dispatcher] table")
    port = section.get("port")
    if isinstance(port, bool) or not isinstance(port, int) or not 1024 <= port <= 65535:
        raise RosterError("[dispatcher] port must be a number from 1024 to 65535")
    if port in {agent.port for agent in load_roster(path)}:
        raise RosterError(f"[dispatcher] port {port} is also an agent's port")
    return port


def find_agent(agents: list[Agent], name: str) -> Agent:
    for agent in agents:
        if agent.name == name:
            return agent
    raise RosterError(f"no agent named '{name}' in the roster")


def check_skills(agents: list[Agent], skills_dir: Path) -> None:
    missing = [a.skill for a in agents if not (skills_dir / a.skill / "SKILL.md").is_file()]
    if missing:
        raise RosterError(
            f"skills not installed in {skills_dir}: {', '.join(sorted(set(missing)))}"
        )


def check_path(path: str, what: str) -> str:
    if not path.startswith("/") or any(c in path for c in "\n\r\t\"`$*?[]()"):
        raise RosterError(f"{what} must be an absolute path without quotes, '$', globs or line breaks")
    return path.rstrip("/") or "/"


def role_name(agent: Agent) -> str:
    return "workflow" if agent.github else "readonly"


def rules_text(template_dir: Path, agent: Agent) -> str:
    """The agent's role rules, followed by the Figma rules for figma agents."""
    parts = [(template_dir / f"rules-{role_name(agent)}.md").read_text(encoding="utf-8").strip("\n")]
    if agent.figma:
        parts.append((template_dir / "rules-figma.md").read_text(encoding="utf-8").strip("\n"))
    return "\n\n".join(parts)


def render(
    template: str, agent: Agent, chat_id: str, project_root: str, slot_dir: str, rules: str = ""
) -> str:
    if not CHAT_ID_PATTERN.match(chat_id):
        raise RosterError("chat id must be a numeric Telegram user id")
    values = {
        "name": agent.name,
        "display": agent.display,
        "skill": agent.skill,
        "role": agent.role,
        "chat_id": chat_id,
        "project_root": check_path(project_root, "project root"),
        "slot_dir": check_path(slot_dir, "slot dir"),
    }
    result = template.replace("{{rules}}", rules.strip("\n"))
    for key, value in values.items():
        result = result.replace("{{" + key + "}}", value)
    leftover = re.findall(r"\{\{[a-z_]+\}\}", result)
    if leftover:
        raise RosterError(f"template has unknown placeholders: {sorted(set(leftover))}")
    return result


def activity_hooks(hooks_dir: str) -> dict:
    """Hooks that run claude/hooks/activity.sh, so the dispatcher knows when the session is idle."""
    if "'" in hooks_dir:
        raise RosterError("hooks dir must not contain quotes")
    script = check_path(hooks_dir, "hooks dir") + "/activity.sh"
    hooks: dict = {}
    for event, matcher, state in ACTIVITY_HOOKS:
        entry: dict = {"hooks": [{"type": "command", "command": f"bash '{script}' {state}", "timeout": 10}]}
        if matcher is not None:
            entry["matcher"] = matcher
        hooks[event] = [entry]
    return hooks


def ask_first_hook(hooks_dir: str, folders: list[str]) -> dict:
    """The hook that runs claude/hooks/ask_first.py. Its "Bash" matcher covers Monitor's commands too."""
    script = check_path(hooks_dir, "hooks dir") + "/ask_first.py"
    command = shlex.join(["python3", script, *folders])
    return {"matcher": "Bash|Edit|Write|NotebookEdit", "hooks": [{"type": "command", "command": command, "timeout": 10}]}


def merged_settings(
    claude_dir: Path,
    agent: Agent,
    project_root: str,
    slot_dir: str,
    repo_dir: str | None = None,
    hooks_dir: str | None = None,
) -> dict:
    """agent-settings.json plus the agent's role file, and figma.json for figma agents.

    Permission lists are concatenated and enabledPlugins tables merged. The agent's own folders,
    its worktree and a workflow agent's ticket slot, go into the rules of auto mode.

    repo_dir is the clone the launcher runs from. Its launcher, hooks and credential helper
    run with the agents' user, so no agent may edit it with its file tools.
    hooks_dir holds activity.sh and ask_first.py; with it, the settings record when the session is
    busy or idle, and ask the human first where a permission rule can't.
    """
    base = json.loads((claude_dir / "agent-settings.json").read_text(encoding="utf-8"))
    extras = [f"role-{role_name(agent)}.json"] + (["figma.json"] if agent.figma else [])
    permissions = base.setdefault("permissions", {})
    for name in extras:
        extra = json.loads((claude_dir / name).read_text(encoding="utf-8"))
        for key, rules in extra.get("permissions", {}).items():
            permissions[key] = permissions.get(key, []) + rules
        base.setdefault("enabledPlugins", {}).update(extra.get("enabledPlugins", {}))
    permissions["defaultMode"] = agent.permission_mode
    folders = [check_path(project_root, "project root")]
    if agent.github:
        folders.append(check_path(slot_dir, "slot dir"))
        # Pre-approve file edits only in the agent's own folder and its ticket slot.
        for folder in folders:
            permissions["allow"].append(f"Edit(/{folder}/**)")
    base["autoMode"]["environment"].append(f"This agent's own folders: {' and '.join(folders)}.")
    if repo_dir is not None:
        permissions.setdefault("deny", []).append(f"Edit(/{check_path(repo_dir, 'repo dir')}/**)")
    if hooks_dir is not None:
        hooks = base.setdefault("hooks", {})
        for event, entries in activity_hooks(hooks_dir).items():
            hooks[event] = hooks.get(event, []) + entries
        hooks["PreToolUse"].append(ask_first_hook(hooks_dir, folders))
    return base


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="roster.py")
    sub = parser.add_subparsers(dest="command", required=True)

    list_cmd = sub.add_parser("list")
    list_cmd.add_argument("roster", type=Path)
    list_cmd.add_argument("--skills-dir", type=Path)

    render_cmd = sub.add_parser("render")
    render_cmd.add_argument("roster", type=Path)
    render_cmd.add_argument("name")
    render_cmd.add_argument("template", type=Path)
    render_cmd.add_argument("--chat-id", required=True)
    render_cmd.add_argument("--project-root", required=True)
    render_cmd.add_argument("--slot-dir", required=True)

    plans_cmd = sub.add_parser("plans")
    plans_cmd.add_argument("roster", type=Path)

    dispatcher_cmd = sub.add_parser("dispatcher")
    dispatcher_cmd.add_argument("roster", type=Path)

    settings_cmd = sub.add_parser("settings")
    settings_cmd.add_argument("roster", type=Path)
    settings_cmd.add_argument("name")
    settings_cmd.add_argument("--claude-dir", type=Path, required=True)
    settings_cmd.add_argument("--project-root", required=True)
    settings_cmd.add_argument("--slot-dir", required=True)
    settings_cmd.add_argument("--repo-dir")
    settings_cmd.add_argument("--hooks-dir")

    args = parser.parse_args(argv)
    try:
        agents = load_roster(args.roster)
        if args.command == "list":
            if args.skills_dir is not None:
                check_skills(agents, args.skills_dir)
            for agent in agents:
                flags = ("yes" if agent.notion else "no", "yes" if agent.github else "no")
                port = str(agent.port) if agent.port is not None else "-"
                model = agent.model or "-"
                figma = "yes" if agent.figma else "no"
                sys.stdout.write(
                    "\t".join((
                        agent.name, agent.display, agent.skill, agent.role, *flags, port, model, figma,
                        agent.permission_mode,
                    )) + "\n"
                )
        elif args.command == "dispatcher":
            sys.stdout.write(f"{load_dispatcher_port(args.roster)}\n")
        elif args.command == "plans":
            for plan, branch in load_plans(args.roster).items():
                sys.stdout.write(f"{plan}\t{branch}\n")
        elif args.command == "render":
            agent = find_agent(agents, args.name)
            template = args.template.read_text(encoding="utf-8")
            rules = rules_text(args.template.parent, agent) if "{{rules}}" in template else ""
            sys.stdout.write(render(template, agent, args.chat_id, args.project_root, args.slot_dir, rules))
        else:
            agent = find_agent(agents, args.name)
            settings = merged_settings(
                args.claude_dir, agent, args.project_root, args.slot_dir, args.repo_dir, args.hooks_dir
            )
            sys.stdout.write(json.dumps(settings, indent=2) + "\n")
    except (RosterError, OSError, json.JSONDecodeError) as exc:
        sys.stderr.write(f"roster: {exc}\n")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
