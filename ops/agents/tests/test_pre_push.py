"""Tests for ops/agents/hooks/pre-push in a real clone with core.hooksPath set."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

HOOKS_DIR = Path(__file__).resolve().parents[1] / "hooks"

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="needs git")


def git(cwd: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
        "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid",
    }
    result = subprocess.run(["git", *args], cwd=cwd, env=env, text=True, capture_output=True, timeout=30)
    if check:
        assert result.returncode == 0, f"git {args} failed:\n{result.stdout}\n{result.stderr}"
    return result


def commit(clone: Path, name: str) -> None:
    (clone / name).write_text(name, encoding="utf-8")
    git(clone, "add", name)
    git(clone, "commit", "-q", "-m", name)


@pytest.fixture
def clone(tmp_path: Path) -> Path:
    origin = tmp_path / "origin.git"
    git(tmp_path, "init", "-q", "--bare", "-b", "master", str(origin))
    work = tmp_path / "work"
    git(tmp_path, "clone", "-q", str(origin), str(work))
    git(work, "commit", "-q", "--allow-empty", "-m", "root")
    git(work, "push", "-q", "origin", "master")
    git(work, "config", "core.hooksPath", str(HOOKS_DIR))
    return work


def push(clone: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return git(clone, "push", "-q", "origin", *args, check=False)


def test_pushes_its_own_ticket_branch(clone: Path) -> None:
    git(clone, "switch", "-q", "-c", "agent/pmj-12-hero-section")
    commit(clone, "a")
    assert push(clone, "HEAD").returncode == 0
    commit(clone, "b")
    assert push(clone, "agent/pmj-12-hero-section").returncode == 0


def test_pushes_a_plan_branch(clone: Path) -> None:
    git(clone, "switch", "-q", "-c", "agent/plan-landing")
    commit(clone, "a")
    assert push(clone, "HEAD").returncode == 0


@pytest.mark.parametrize("branch", ["master", "release/v2.0.0", "versions/v1.4.1", "feature/x", "agent/other"])
def test_refuses_any_other_current_branch(clone: Path, branch: str) -> None:
    if branch != "master":
        git(clone, "switch", "-q", "-c", branch)
    commit(clone, "a")
    result = push(clone, "HEAD")
    assert result.returncode != 0
    assert "agents push only from their own" in result.stderr


def test_refuses_a_detached_head(clone: Path) -> None:
    git(clone, "switch", "-q", "--detach")
    result = push(clone, "HEAD:refs/heads/agent/pmj-1-x")
    assert result.returncode != 0
    assert "detached HEAD" in result.stderr


@pytest.mark.parametrize(
    "refspec, reason",
    [
        ("HEAD:master", "only refs/heads/agent/pmj-3-x may be pushed, not refs/heads/master"),
        ("HEAD:release/v2.0.0", "not refs/heads/release/v2.0.0"),
        ("HEAD:agent/pmj-4-other", "not refs/heads/agent/pmj-4-other"),
        ("HEAD~1:refs/heads/agent/pmj-3-x", "only the current branch agent/pmj-3-x may be pushed"),
    ],
)
def test_refuses_other_targets_from_a_ticket_branch(clone: Path, refspec: str, reason: str) -> None:
    git(clone, "switch", "-q", "-c", "agent/pmj-3-x")
    commit(clone, "a")
    result = push(clone, refspec)
    assert result.returncode != 0
    assert reason in result.stderr


def test_refuses_tags_and_deletion(clone: Path) -> None:
    git(clone, "switch", "-q", "-c", "agent/pmj-5-x")
    commit(clone, "a")
    assert push(clone, "HEAD").returncode == 0
    git(clone, "tag", "v9")
    assert "not refs/tags/v9" in push(clone, "v9").stderr
    deletion = push(clone, ":agent/pmj-5-x")
    assert deletion.returncode != 0
    assert "deleting refs/heads/agent/pmj-5-x is not allowed" in deletion.stderr


def test_refuses_a_force_push(clone: Path) -> None:
    git(clone, "switch", "-q", "-c", "agent/pmj-6-x")
    commit(clone, "a")
    commit(clone, "b")
    assert push(clone, "HEAD").returncode == 0
    git(clone, "reset", "-q", "--hard", "HEAD~1")
    commit(clone, "c")
    result = push(clone, "--force", "HEAD")
    assert result.returncode != 0
    assert "force pushes are not allowed" in result.stderr
