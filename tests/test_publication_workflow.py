# tests/test_publication_workflow.py
#
# SPDX-License-Identifier: BSD-3-Clause
"""
.github/workflows/ai-learn-publish.yml: run its own shell steps end to end.

Each ``run:`` step of the ``plan`` and ``draft-pull-request`` jobs is executed
as written, in order, against a local bare repository standing in for GitHub.
``gh`` is a recording stand-in, ``uses:`` steps are emulated (checkout = clone,
artifact = file copy) and the dependency install is skipped (the test
environment already has the docs requirements). A ``${{ }}`` expression the
test does not know fails the test, so the workflow cannot grow an input the
test silently ignores.

Linux only: the workflow runs on ubuntu-latest, and its shell uses GNU tools.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest
import yaml
from conftest import _SKIP, REPO

WORKFLOW = REPO / ".github" / "workflows" / "ai-learn-publish.yml"
SKIPPED_STEPS = {"Install what the docs build installs"}  # already installed here
EXPRESSION = re.compile(r"\$\{\{\s*([^}]+?)\s*\}\}")

pytestmark = pytest.mark.skipif(
    not sys.platform.startswith("linux") or not shutil.which("bash") or not shutil.which("git"),
    reason="the workflow's shell runs on ubuntu-latest (bash, GNU tools, git)",
)

FAKE_GH = """#!/usr/bin/env bash
# Recording stand-in for the GitHub CLI.
printf '%s\\n' "$*" >> "$FAKE_GH_LOG"
case "$1 $2" in
  "pr list") printf '%s\\n' "${FAKE_GH_PR_LIST:-}" ;;
  "pr create")
    for ((i = 1; i <= $#; i++)); do
      if [ "${!i}" = "--body-file" ]; then j=$((i + 1)); cp "${!j}" "$FAKE_GH_BODY"; fi
    done
    echo "https://github.com/example/site/pull/7" ;;
  "auth setup-git") ;;
  *) echo "unexpected gh call: $*" >&2; exit 2 ;;
esac
"""


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
    ).stdout


class Runner:
    """Run one job's steps with GitHub's files and expressions emulated."""

    def __init__(self, tmp: Path, origin: Path, inputs: dict[str, str]):
        self.tmp, self.origin, self.inputs = tmp, origin, inputs
        (tmp / "home").mkdir(parents=True, exist_ok=True)
        self.bin = tmp / "bin"
        self.bin.mkdir()
        gh = self.bin / "gh"
        gh.write_text(FAKE_GH, encoding="utf-8")
        gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
        (self.bin / "python").symlink_to(sys.executable)
        self.gh_log, self.body = tmp / "gh.log", tmp / "pr-body.md"
        self.gh_log.touch()
        self.gh_pr_list = ""
        self.needs: dict[str, str] = {}

    def gh_calls(self) -> list[str]:
        return self.gh_log.read_text(encoding="utf-8").splitlines()

    def _expand(self, text: str, outputs: dict, temp: Path) -> str:
        def value(match: re.Match) -> str:
            expr = match.group(1)
            known = {
                "github.token": "fake-token",
                "github.repository": "example/site",
                "github.event.repository.default_branch": "main",
                "runner.temp": str(temp),
                "inputs.request_id": self.inputs["request_id"],
                "inputs.request_json": self.inputs["request_json"],
            }
            if expr in known:
                return known[expr]
            step = re.fullmatch(r"steps\.([\w-]+)\.outputs\.([\w-]+)", expr)
            if step:
                return outputs.get(step.group(1), {}).get(step.group(2), "")
            need = re.fullmatch(r"needs\.plan\.outputs\.([\w-]+)", expr)
            if need:
                return self.needs.get(need.group(1), "")
            raise AssertionError(f"the test does not know the expression {expr!r}")

        return EXPRESSION.sub(value, text)

    def run(self, job_name: str, stop_after: str | None = None) -> dict:
        """Run a job; return ``{"ok", "outputs", "workdir", "temp", "summary", "error"}``."""
        job = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"][job_name]
        workdir, temp = self.tmp / job_name, self.tmp / f"{job_name}-temp"
        temp.mkdir()
        files = {name: temp / f"github_{name}" for name in ("output", "env", "step_summary")}
        for path in files.values():
            path.touch()
        outputs: dict[str, dict[str, str]] = {}
        extra_env: dict[str, str] = {}
        job_env = {k: str(v) for k, v in (job.get("env") or {}).items()}
        for step in job["steps"]:
            condition = step.get("if")
            if condition:
                # The only step condition the workflow uses.
                assert condition == "steps.terminal.outputs.done != 'true'", condition
                if outputs.get("terminal", {}).get("done") == "true":
                    continue
            if "uses" in step:
                self._emulate(step["uses"], workdir, temp, step.get("with") or {}, outputs)
                continue
            if step.get("name") in SKIPPED_STEPS:
                continue
            files["output"].write_text("", encoding="utf-8")
            env = {
                **os.environ,
                "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
                "RUNNER_TEMP": str(temp),
                "GITHUB_OUTPUT": str(files["output"]),
                "GITHUB_ENV": str(files["env"]),
                "GITHUB_STEP_SUMMARY": str(files["step_summary"]),
                "FAKE_GH_LOG": str(self.gh_log),
                "FAKE_GH_PR_LIST": self.gh_pr_list,
                "FAKE_GH_BODY": str(self.body),
                "HOME": str(self.tmp / "home"),
                "GIT_CONFIG_NOSYSTEM": "1",
                **extra_env,
            }
            for key, raw in {**job_env, **(step.get("env") or {})}.items():
                env[key] = self._expand(str(raw), outputs, temp)
            script = self._expand(step["run"], outputs, temp)
            proc = subprocess.run(
                ["bash", "-e", "-c", script],
                check=False,
                cwd=workdir,
                env=env,
                capture_output=True,
                text=True,
            )
            if proc.returncode != 0:
                return {
                    "ok": False,
                    "error": f"{step.get('name')}: {proc.stdout}{proc.stderr}",
                    "outputs": outputs,
                    "workdir": workdir,
                    "temp": temp,
                }
            if step.get("id"):
                outputs[step["id"]] = dict(
                    line.split("=", 1)
                    for line in files["output"].read_text(encoding="utf-8").splitlines()
                    if "=" in line
                )
            for line in files["env"].read_text(encoding="utf-8").splitlines():
                key, _, value = line.partition("=")
                extra_env[key] = value
            if stop_after and step.get("name") == stop_after:
                break
        return {
            "ok": True,
            "error": "",
            "outputs": outputs,
            "workdir": workdir,
            "temp": temp,
            "summary": files["step_summary"].read_text(encoding="utf-8"),
        }

    def _emulate(self, uses: str, workdir: Path, temp: Path, with_: dict, outputs: dict) -> None:
        if uses.startswith("actions/checkout@"):
            subprocess.run(
                ["git", "clone", "-q", "--branch", "main", str(self.origin), str(workdir)],
                check=True,
            )
        elif uses.startswith("actions/upload-artifact@"):
            # Upload exactly what `path:` names: a folder, or a single file.
            source = Path(self._expand(with_["path"], outputs, temp))
            if source.is_dir():
                shutil.copytree(source, self.tmp / "artifact")
            else:
                (self.tmp / "artifact").mkdir()
                shutil.copyfile(source, self.tmp / "artifact" / source.name)
        elif uses.startswith("actions/download-artifact@"):
            shutil.copytree(self.tmp / "artifact", Path(self._expand(with_["path"], outputs, temp)))
        elif not uses.startswith("actions/setup-python@"):
            raise AssertionError(f"the test does not emulate {uses}")

    def publish(self) -> tuple[dict, dict | None]:
        plan = self.run("plan")
        if not plan["ok"] or plan["outputs"]["terminal"]["done"] == "true":
            return plan, None
        self.needs = {
            "done": plan["outputs"]["terminal"]["done"],
            "branch": plan["outputs"]["terminal"]["branch"],
            "short_id": plan["outputs"]["terminal"]["short_id"],
            "prefix": plan["outputs"]["root"]["prefix"],
            "title": plan["outputs"]["meta"]["title"],
        }
        return plan, self.run("draft-pull-request")


def _request(revision: str, title: str = "Bayesian Regression") -> dict:
    return {
        "contract": "learn.publication-request.v1",
        "action": "publish",
        "base_revision": revision,
        "created_at": "2026-12-21T14:47:57Z",
        "artifact_id": "auto",
        "author": "community",
        "default_enabled": False,
        "draft": {
            "contract": "learn.record-creation-draft.v1",
            "kind": "topic",
            "title": title,
            "summary": "Bayesian regression places distributions over model parameters.",
            "domains": ["statistics"],
            "sections": [
                {"id": "key-concepts", "title": "Key concepts", "body": "Prior and posterior."}
            ],
            "evidence_gaps": [],
            "related_questions": [],
            "provenance": {
                "authorship": "ai-generated",
                "model": "stub/test",
                "generated_at": "2026-12-21T14:47:57.505Z",
                "base_revision": revision,
                "context_ids": [],
            },
        },
    }


@pytest.fixture
def site(tmp_path: Path) -> tuple[Path, Path]:
    """A committed copy of this repository and a bare ``origin`` holding it."""
    work = tmp_path / "seed"
    shutil.copytree(REPO, work, ignore=_SKIP)
    _git(work, "init", "-q", "-b", "main")
    _git(work, "-c", "user.name=t", "-c", "user.email=t@t", "add", "-A")
    _git(work, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "seed")
    origin = tmp_path / "origin.git"
    _git(tmp_path, "clone", "-q", "--bare", str(work), str(origin))
    (tmp_path / "home").mkdir()
    revision = json.loads(
        subprocess.run(
            [sys.executable, "tools/learn_content.py", "validate", "--json"],
            cwd=work,
            check=True,
            capture_output=True,
            text=True,
        ).stdout
    )["revision"]
    return origin, revision


def _runner(tmp_path: Path, origin: Path, request: dict, *, request_id: str | None = None):
    raw = json.dumps(request, sort_keys=True, separators=(",", ":"))
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    return Runner(
        tmp_path, origin, {"request_id": request_id or digest, "request_json": raw}
    ), digest


def test_a_request_becomes_one_draft_pull_request_of_canonical_json(tmp_path, site):
    origin, revision = site
    runner, digest = _runner(tmp_path, origin, _request(revision))
    plan, draft = runner.publish()
    assert plan["ok"], plan["error"]
    assert draft["ok"], draft["error"]
    branch = f"ai-learn/{digest[:20]}"
    changed = _git(origin, "diff", "--name-only", "main", branch).split()
    assert changed and all(re.fullmatch(r"docs/learn-ai/.+\.json", n) for n in changed)
    (create,) = [c for c in runner.gh_calls() if c.startswith("pr create")]
    assert "--draft" in create and "--base main" in create and f"--head {branch}" in create
    assert "[AI Learn draft] Bayesian Regression" in create
    assert "None: the catalog is still at" in runner.body.read_text(encoding="utf-8")


def test_the_draft_lists_what_changed_since_it_was_generated(tmp_path, site):
    origin, revision = site
    clone = tmp_path / "editor"
    _git(tmp_path, "clone", "-q", str(origin), str(clone))
    page = clone / "docs" / "learn-ai" / "index.json"
    data = json.loads(page.read_text(encoding="utf-8"))
    data["title"] = str(data.get("title", "Learn")) + " (edited after the draft)"
    page.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    _git(clone, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qam", "edit")
    _git(clone, "push", "-q", "origin", "HEAD:main")
    runner, _ = _runner(tmp_path / "run", origin, _request(revision))
    plan, draft = runner.publish()
    assert plan["ok"] and draft["ok"], plan["error"] + (draft or {}).get("error", "")
    body = runner.body.read_text(encoding="utf-8")
    assert f"Generated against `{revision}`" in body and "index.json (changed)" in body


def test_a_request_with_a_review_already_does_nothing(tmp_path, site):
    origin, revision = site
    runner, _ = _runner(tmp_path, origin, _request(revision))
    runner.gh_pr_list = "https://github.com/example/site/pull/3"
    plan, draft = runner.publish()
    assert plan["ok"] and plan["outputs"]["terminal"]["done"] == "true"
    assert draft is None
    assert not [c for c in runner.gh_calls() if c.startswith("pr create")]


@pytest.mark.parametrize("bad_id", ["0" * 64, "not-hex"])
def test_a_request_id_that_does_not_name_the_bytes_stops_the_plan(tmp_path, site, bad_id):
    origin, revision = site
    runner, _ = _runner(tmp_path, origin, _request(revision), request_id=bad_id)
    plan, draft = runner.publish()
    assert not plan["ok"] and draft is None


def test_a_rerun_reuses_its_own_branch_and_refuses_a_different_one(tmp_path, site):
    origin, revision = site
    first, digest = _runner(tmp_path / "first", origin, _request(revision))
    plan, draft = first.publish()
    assert plan["ok"] and draft["ok"], plan["error"] + draft["error"]
    # Simulate a run that died after pushing: the review was never opened.
    # The same request finds its identical branch and opens the review.
    again, _ = _runner(tmp_path / "again", origin, _request(revision))
    plan, draft = again.publish()
    assert draft["ok"], draft["error"]
    assert "Reusing the identical branch" in draft["summary"]
    # Someone pushed other content to that branch: refuse to overwrite it.
    clone = tmp_path / "intruder"
    _git(tmp_path, "clone", "-q", "--branch", f"ai-learn/{digest[:20]}", str(origin), str(clone))
    (clone / "docs" / "learn-ai" / "index.json").write_text("{}\n", encoding="utf-8")
    _git(clone, "-c", "user.name=x", "-c", "user.email=x@x", "commit", "-qam", "other")
    _git(clone, "push", "-q", "origin", "HEAD")
    third, _ = _runner(tmp_path / "third", origin, _request(revision))
    _, refused = third.publish()
    assert not refused["ok"] and "different content" in refused["error"]


def test_the_write_job_refuses_a_patch_outside_canonical_json(tmp_path, site):
    origin, revision = site
    runner, _ = _runner(tmp_path, origin, _request(revision))
    plan = runner.run("plan")
    assert plan["ok"], plan["error"]
    patch = tmp_path / "artifact" / "publication.patch"
    patch.write_text(
        "diff --git a/tools/evil.py b/tools/evil.py\nnew file mode 100644\n"
        "--- /dev/null\n+++ b/tools/evil.py\n@@ -0,0 +1 @@\n+print('x')\n",
        encoding="utf-8",
    )
    runner.needs = {
        "done": "false",
        "branch": plan["outputs"]["terminal"]["branch"],
        "short_id": plan["outputs"]["terminal"]["short_id"],
        "prefix": plan["outputs"]["root"]["prefix"],
        "title": plan["outputs"]["meta"]["title"],
    }
    draft = runner.run("draft-pull-request")
    assert not draft["ok"] and "only docs/learn-ai/*.json" in draft["error"]
    assert "ai-learn/" not in _git(origin, "branch", "--list")


def test_jobs_keep_code_and_write_access_apart():
    jobs = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]
    assert jobs["plan"]["permissions"] == {"contents": "read", "pull-requests": "read"}
    assert jobs["draft-pull-request"]["permissions"] == {
        "contents": "write",
        "pull-requests": "write",
    }
    writer = "\n".join(s.get("run", "") for s in jobs["draft-pull-request"]["steps"])
    assert not re.search(r"\b(python3?|pip|nox|bash \S+\.sh)\b|tools/|\.github/", writer)
    actions = [s["uses"].split("@")[0] for s in jobs["draft-pull-request"]["steps"] if "uses" in s]
    assert actions == ["actions/checkout", "actions/download-artifact"]
