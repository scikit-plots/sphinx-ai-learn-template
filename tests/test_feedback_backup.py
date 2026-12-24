# SPDX-License-Identifier: BSD-3-Clause
"""Feedback backup: the list and the workflow fit every copy of the template."""

from __future__ import annotations

import importlib.util
import re
import subprocess
import sys

import pytest
from conftest import REPO

_SPEC = importlib.util.spec_from_file_location(
    "feedback_backup", REPO / "tools" / "feedback_backup.py"
)
backup = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = backup
_SPEC.loader.exec_module(backup)
CONFIG = REPO / ".github" / "feedback-backup.json"
WORKFLOW = (REPO / ".github" / "workflows" / "feedback-backup.yml").read_text(encoding="utf-8")


def test_the_site_is_the_repository_of_the_workflow(monkeypatch):
    monkeypatch.setenv("GITHUB_REPOSITORY", "ada/my-course")
    (sources,) = backup.read_config(CONFIG).values()
    assert {str(row.place) for row in sources} == {"github:ada/my-course@main"}
    assert (
        str(backup.name_target("github", sources[0].site))
        == "github:ada/my-course-feedback-backup@main"
    )


def test_the_list_finds_a_rating_and_nothing_else(monkeypatch):
    monkeypatch.setenv("GITHUB_REPOSITORY", "ada/my-course")
    (sources,) = backup.read_config(CONFIG).values()
    ratings = next(row for row in sources if row.store == "learn-ratings")
    (rule,) = map(backup.pattern, ratings.files)
    assert rule.fullmatch("docs/learn-ai/topics/one/feedback/summary/generation-1/event-1.json")
    assert not rule.fullmatch("docs/learn-ai/topics/one/index.json")


def test_the_workflow_offers_what_the_helper_knows(monkeypatch):
    monkeypatch.setenv("GITHUB_REPOSITORY", "ada/my-course")
    (sources,) = backup.read_config(CONFIG).values()
    options = [row.split(", ") for row in re.findall(r"options: \[(.*)\]", WORKFLOW)]
    assert set(options[0]) == {"all", *(row.store for row in sources)}
    assert options[1] == ["stores", *backup.PLATFORMS]
    assert options[2] == ["preset", *backup.PLATFORMS]
    assert "vars.FEEDBACK_BACKUP_NIGHTLY == 'true'" in WORKFLOW
    assert "${{" not in WORKFLOW.split("run: |")[1]


@pytest.mark.skipif(sys.platform == "win32", reason="the workflow runs on Linux")
def test_a_rating_reaches_the_backup(tmp_path, monkeypatch):
    def git(*args, cwd=None):
        subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)

    monkeypatch.setattr(backup, "PROTOCOLS", "file")
    monkeypatch.setattr(backup, "PLATFORMS", {"github": (tmp_path.as_uri() + "/{}", "user")})
    monkeypatch.setenv("GITHUB_REPOSITORY", "ada/my-course")
    site, copy = tmp_path / "ada/my-course", tmp_path / "ada/my-course-feedback-backup"
    name = "docs/learn-ai/topics/one/feedback/summary/generation-1/event-1.json"
    (site / name).parent.mkdir(parents=True)
    (site / name).write_text("{}", encoding="utf-8")
    git("init", "-q", "-b", "main", str(site))
    git("add", "-A", cwd=site)
    git("-c", "user.name=a", "-c", "user.email=a@example.invalid", "commit", "-qm", "x", cwd=site)
    git("init", "-q", "--bare", str(copy))
    assert backup.main(["--config", str(CONFIG), "run", "--to", "github"]) == 0
    listed = subprocess.run(
        ["git", "ls-tree", "-r", "--name-only", "main"],
        cwd=copy,
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    assert listed.split() == ["learn-ratings/github/ada/my-course/" + name]
