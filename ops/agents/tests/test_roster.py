"""Tests for ops/agents/lib/roster.py."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

AGENTS_DIR = Path(__file__).resolve().parents[1]
ROSTER_FILE = AGENTS_DIR / "agents.toml"
TEMPLATE_FILE = AGENTS_DIR / "prompts" / "team-rules.md"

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
        "amelia-1", "amelia-2", "murat", "smithy",
    ]
    skills = {a.name: a.skill for a in agents}
    assert skills["lead"] == "bmad"
    assert skills["sofia"] == "bmad-agent-po"
    assert skills["amelia-1"] == skills["amelia-2"] == "bmad-agent-dev"
    assert skills["murat"] == "bmad-tea"
    assert skills["smithy"] == "bmad-toolsmith"
    assert [a.name for a in agents if a.notion] == ["sofia", "amelia-1", "amelia-2"]


def test_notion_flag_defaults_to_false_and_must_be_a_boolean(tmp_path: Path) -> None:
    entry = '[[agent]]\nname = "a"\ndisplay = "A"\nskill = "bmad"\nrole = "r"\n'
    assert roster.load_roster(write(tmp_path, entry))[0].notion is False
    assert roster.load_roster(write(tmp_path, entry + "notion = true\n"))[0].notion is True
    with pytest.raises(roster.RosterError, match="'notion' must be true or false"):
        roster.load_roster(write(tmp_path, entry + 'notion = "yes"\n'))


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
    text = '[[agent]]\nname = "a"\ndisplay = "A"\nskill = "s"\nrole = "r"\nport = "1"\n'
    with pytest.raises(roster.RosterError, match="unknown keys"):
        roster.load_roster(write(tmp_path, text))


def test_tab_in_value_is_refused(tmp_path: Path) -> None:
    text = '[[agent]]\nname = "a"\ndisplay = "A\\tB"\nskill = "s"\nrole = "r"\n'
    with pytest.raises(roster.RosterError, match="tabs"):
        roster.load_roster(write(tmp_path, text))


def test_render_fills_every_placeholder() -> None:
    agents = roster.load_roster(ROSTER_FILE)
    sofia = roster.find_agent(agents, "sofia")
    text = roster.render(
        TEMPLATE_FILE.read_text(encoding="utf-8"), sofia, "412587349", "/home/pmj/pmj/agents/sofia/"
    )
    assert "{{" not in text
    assert "You are Sofia" in text
    assert "`bmad-agent-po`" in text
    assert "chat_id `412587349`" in text
    assert "`{project-root}` is `/home/pmj/pmj/agents/sofia`" in text
    assert "/home/pmj/pmj/agents/sofia/.claude/skills/bmad-agent-po" in text


def test_render_refuses_a_non_numeric_chat_id() -> None:
    agent = roster.Agent(name="a", display="A", skill="s", role="r")
    with pytest.raises(roster.RosterError, match="numeric"):
        roster.render("{{chat_id}}", agent, "12; rm -rf /", "/x")


def test_render_refuses_unknown_placeholders() -> None:
    agent = roster.Agent(name="a", display="A", skill="s", role="r")
    with pytest.raises(roster.RosterError, match="unknown placeholders"):
        roster.render("{{nope}}", agent, "1", "/x")


@pytest.mark.parametrize("root", ["relative/path", "/a\nb", '/a"b', "/a$b"])
def test_render_refuses_a_bad_project_root(root: str) -> None:
    agent = roster.Agent(name="a", display="A", skill="s", role="r")
    with pytest.raises(roster.RosterError, match="project root"):
        roster.render("{{project_root}}", agent, "1", root)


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
    assert len(lines) == 10
    assert lines[0].split("\t")[:3] == ["lead", "Lead", "bmad"]
    assert lines[0].split("\t")[4] == "no"
    assert [line.split("\t")[4] for line in lines].count("yes") == 3
