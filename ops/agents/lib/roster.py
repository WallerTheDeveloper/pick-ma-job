"""Read the agent roster (ops/agents/agents.toml) for launch.sh.

Commands:
  list <roster> [--skills-dir DIR]
      One line per agent: name, display, skill, role and notion ("yes" or "no"),
      separated by tabs.
      With --skills-dir, fail if an agent's skill folder is missing there.
  render <roster> <name> <template> --chat-id ID --project-root DIR
      Print the template with {{name}}, {{display}}, {{skill}}, {{role}},
      {{chat_id}} and {{project_root}} filled in for that agent.

Exits 1 with a message on stderr when the roster is invalid.
"""

from __future__ import annotations

import argparse
import re
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path

NAME_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")
CHAT_ID_PATTERN = re.compile(r"^[0-9]{1,20}$")
FIELDS = ("name", "display", "skill", "role")
OPTIONAL_FIELDS = ("notion",)


class RosterError(Exception):
    """The roster file or a lookup in it is invalid."""


@dataclass(frozen=True)
class Agent:
    name: str
    display: str
    skill: str
    role: str
    notion: bool = False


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
        unknown = set(entry) - set(FIELDS) - set(OPTIONAL_FIELDS)
        if unknown:
            raise RosterError(f"agent #{index}: unknown keys {sorted(unknown)}")
        notion = entry.get("notion", False)
        if not isinstance(notion, bool):
            raise RosterError(f"agent #{index}: 'notion' must be true or false")
        if not NAME_PATTERN.match(values["name"]):
            raise RosterError(
                f"agent #{index}: name '{values['name']}' must be lowercase letters, digits and '-'"
            )
        if not NAME_PATTERN.match(values["skill"]):
            raise RosterError(f"agent #{index}: skill '{values['skill']}' is not a valid skill name")
        if values["name"] in seen:
            raise RosterError(f"agent name '{values['name']}' appears twice")
        seen.add(values["name"])
        agents.append(Agent(**values, notion=notion))
    return agents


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


def render(template: str, agent: Agent, chat_id: str, project_root: str) -> str:
    if not CHAT_ID_PATTERN.match(chat_id):
        raise RosterError("chat id must be a numeric Telegram user id")
    if not project_root.startswith("/") or any(c in project_root for c in "\n\r\t\"`$"):
        raise RosterError("project root must be an absolute path without quotes, '$' or line breaks")
    values = {
        "name": agent.name,
        "display": agent.display,
        "skill": agent.skill,
        "role": agent.role,
        "chat_id": chat_id,
        "project_root": project_root.rstrip("/") or "/",
    }
    result = template
    for key, value in values.items():
        result = result.replace("{{" + key + "}}", value)
    leftover = re.findall(r"\{\{[a-z_]+\}\}", result)
    if leftover:
        raise RosterError(f"template has unknown placeholders: {sorted(set(leftover))}")
    return result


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

    args = parser.parse_args(argv)
    try:
        agents = load_roster(args.roster)
        if args.command == "list":
            if args.skills_dir is not None:
                check_skills(agents, args.skills_dir)
            for agent in agents:
                fields = (agent.name, agent.display, agent.skill, agent.role, "yes" if agent.notion else "no")
                sys.stdout.write("\t".join(fields) + "\n")
        else:
            agent = find_agent(agents, args.name)
            template = args.template.read_text(encoding="utf-8")
            sys.stdout.write(render(template, agent, args.chat_id, args.project_root))
    except (RosterError, OSError) as exc:
        sys.stderr.write(f"roster: {exc}\n")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
