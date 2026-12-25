# tests/test_vendor_workflow.py
#
# SPDX-License-Identifier: BSD-3-Clause
"""
.github/workflows/vendor-upstream.yml: one update pull request, never two.

The workflow's own steps run as written against a local repository that stands
in for GitHub. The steps that fetch scikit-plots and test the candidate are
left out: a test writes the files that they would leave. ``gh`` is a small
stand-in that keeps the pull requests in a file.

Linux only: the workflow runs on ubuntu-latest.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml
from conftest import REPO

WORKFLOW = REPO / ".github" / "workflows" / "vendor-upstream.yml"
STEPS = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]["propose"]["steps"]
LEFT_OUT = ("Re-resolve the upstream ref and re-vendor", "Test the candidate before proposing it")
SITE, OWNER = "example/site", "example"
OLD, NEW, NEWEST = "a" * 40, "b" * 40, "c" * 40

pytestmark = pytest.mark.skipif(
    not sys.platform.startswith("linux") or not shutil.which("bash") or not shutil.which("git"),
    reason="the workflow's shell runs on ubuntu-latest",
)

GH = '''#!{python}
"""A GitHub that knows pull requests: open, find by owner:branch, change."""
import json, os, sys
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
store, args = Path(os.environ["GH_STORE"]), sys.argv[1:]
prs = json.loads(store.read_text())
fields = dict(a.split("=", 1) for f, a in zip(args, args[1:]) if f == "-f")
option = lambda name: args[args.index(name) + 1]
if args[:2] == ["pr", "create"]:
    head = os.environ["GITHUB_REPOSITORY_OWNER"] + ":" + option("--head")
    if any(p["head"] == head and p["state"] == "open" for p in prs):
        sys.exit("a pull request for this branch already exists")
    text = dict(title=option("--title"), body=option("--body"))
    prs.append(dict(number=len(prs) + 1, head=head, state="open", **text))
    print("https://github.test/pull/%d" % len(prs))
elif args[:2] == ["pr", "view"]:  # as the real one: also a merged or closed one, and one of a fork
    sys.exit(0 if any(p["head"].endswith(":" + args[2]) for p in prs) else 1)
elif args[0] == "api" and "PATCH" in args:
    site, _, number = next(a for a in args if a.startswith("repos/")).rpartition("/pulls/")
    assert site == "repos/" + os.environ["GITHUB_REPOSITORY"], site
    prs[int(number) - 1].update(fields)
elif args[0] == "api" and args[2:] == ["--jq", ".[0].number // empty"]:
    query = parse_qs(urlsplit(args[1]).query)
    found = [p for p in prs if p["state"] == query["state"][0] and p["head"] == query["head"][0]]
    print(found[0]["number"] if found else "")
else:
    sys.exit("unexpected gh call: %s" % args)
store.write_text(json.dumps(prs))
'''

#: Stands in for tools/sphinx_ext_vendor.py: every vendored file names the locked commit.
CHECK = """import json, sys
from pathlib import Path
commit = json.loads(Path("sphinx-ext.lock.json").read_text())["source"]["commit"]
same = all(commit in p.read_text() for p in Path("vendor").glob("*.py"))
sys.exit(0 if same else "vendor/ differs from the lock")
"""


def git(cwd: Path, *args: str) -> str:
    done = subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)
    return done.stdout.strip()


class Site:
    """The repository on GitHub, and what a person and the workflow do with it."""

    def __init__(self, tmp: Path, default: str = "main"):
        self.tmp, self.origin, self.default, self.runs = tmp, tmp / "origin.git", default, 0
        self.store = tmp / "pulls.json"
        self.store.write_text("[]", encoding="utf-8")
        (tmp / "bin").mkdir()
        gh = tmp / "bin" / "gh"
        gh.write_text(GH.replace("{python}", sys.executable), encoding="utf-8")
        gh.chmod(0o755)
        (tmp / "bin" / "python").symlink_to(sys.executable)
        config = tmp / "gitconfig"
        config.write_text(
            "[user]\n\tname = person\n\temail = person@example.invalid\n"
            f"[init]\n\tdefaultBranch = {default}\n"
            f'[url "{self.origin}"]\n'
            f"\tinsteadOf = https://x-access-token:fake-token@github.com/{SITE}.git\n",
            encoding="utf-8",
        )
        self.env = {
            "PATH": f"{tmp / 'bin'}{os.pathsep}{os.environ['PATH']}",
            "HOME": str(tmp),
            "GIT_CONFIG_GLOBAL": str(config),
            "GIT_CONFIG_NOSYSTEM": "1",
            "GH_STORE": str(self.store),
            "GITHUB_REPOSITORY": SITE,
            "GITHUB_REPOSITORY_OWNER": OWNER,
        }
        os.environ["GIT_CONFIG_GLOBAL"] = str(config)
        git(tmp, "init", "-q", "--bare", str(self.origin))
        self.person = self.clone("person")
        (self.person / "tools").mkdir()
        (self.person / "tools" / "sphinx_ext_vendor.py").write_text(CHECK, encoding="utf-8")
        self.write(self.person, OLD, ("a.py", "gone.py"))
        self.save("page.md", "one\n")

    def clone(self, name: str) -> Path:
        git(self.tmp, "clone", "-q", str(self.origin), str(self.tmp / name))
        return self.tmp / name

    @staticmethod
    def write(tree: Path, commit: str, files: tuple[str, ...]) -> None:
        """What ``sphinx_ext_vendor.py sync`` leaves: the folder and its lock."""
        shutil.rmtree(tree / "vendor", ignore_errors=True)
        (tree / "vendor").mkdir()
        for name in files:
            (tree / "vendor" / name).write_text(f"{name} {commit}\n", encoding="utf-8")
        lock = {"source": {"commit": commit, "ref": "main"}}
        (tree / "sphinx-ext.lock.json").write_text(
            json.dumps(lock, indent=2) + "\n", encoding="utf-8"
        )

    def save(self, name: str, text: str) -> None:
        """A person changes one file on the default branch."""
        (self.person / name).write_text(text, encoding="utf-8")
        git(self.person, "add", "-A")
        git(self.person, "commit", "-q", "-m", name)
        git(self.person, "push", "-q", "origin", f"HEAD:{self.default}")

    def request(self, commit: str, files=("a.py",), meanwhile=None) -> tuple[int, str]:
        """One run for *commit*, *meanwhile* after its checkout: exit code and summary."""
        self.runs += 1
        tree, temp = self.clone(f"run{self.runs}"), self.tmp / f"temp{self.runs}"
        temp.mkdir()
        self.write(tree, commit, files)
        if meanwhile:
            meanwhile()
        known = {"github.token": "fake-token", "inputs.ref": ""}
        summary = temp / "summary.md"
        summary.touch()
        for step in STEPS:
            if "run" not in step or step["name"] in LEFT_OUT:
                continue
            if "if" in step:
                name, wanted = re.fullmatch(r"(\S+) == '(\w+)'", step["if"]).groups()
                if known.get(name) != wanted:
                    continue
            env = {
                key: re.sub(r"\$\{\{ (\S+) \}\}", lambda m: known[m.group(1)], value)
                for key, value in step.get("env", {}).items()
            }
            output = temp / "output"
            output.write_text("", encoding="utf-8")
            done = subprocess.run(
                ["bash", "-e", "-c", step["run"]],
                cwd=tree,
                capture_output=True,
                text=True,
                check=False,
                env={
                    **self.env,
                    **env,
                    "RUNNER_TEMP": str(temp),
                    "GITHUB_OUTPUT": str(output),
                    "GITHUB_STEP_SUMMARY": str(summary),
                },
            )
            if done.returncode:
                return done.returncode, done.stdout + done.stderr
            for line in output.read_text(encoding="utf-8").splitlines():
                key, value = line.split("=", 1)
                known[f"steps.{step['id']}.outputs.{key}"] = value
        return 0, summary.read_text(encoding="utf-8")

    def propose(self, *args, **kwargs) -> str:
        code, text = self.request(*args, **kwargs)
        assert code == 0, text
        return text

    def pulls(self, state: str = "open") -> list[dict]:
        return [
            p for p in json.loads(self.store.read_text(encoding="utf-8")) if p["state"] == state
        ]

    def merge(self, number: int) -> None:
        """Press the button: fails on a conflict, as GitHub does. The branch stays."""
        pulls = json.loads(self.store.read_text(encoding="utf-8"))
        pull = pulls[number - 1]
        git(self.person, "pull", "-q", "--ff-only", "origin", self.default)
        git(self.person, "fetch", "-q", "origin", pull["head"].split(":")[1])
        git(self.person, "merge", "-q", "--no-ff", "-m", f"Merge #{number}", "FETCH_HEAD")
        git(self.person, "push", "-q", "origin", f"HEAD:{self.default}")
        pull["state"] = "merged"
        self.store.write_text(json.dumps(pulls), encoding="utf-8")

    def content(self) -> tuple[str, list[str], str]:
        """The default branch: the locked commit, the vendored names, and the page."""
        git(self.person, "pull", "-q", "--ff-only", "origin", self.default)
        lock = json.loads((self.person / "sphinx-ext.lock.json").read_text(encoding="utf-8"))
        names = sorted(p.name for p in (self.person / "vendor").iterdir())
        return (
            lock["source"]["commit"],
            names,
            (self.person / "page.md").read_text(encoding="utf-8"),
        )


@pytest.fixture
def site(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    return Site(tmp_path)


def test_a_second_request_renews_the_open_pull_request(site):
    """Two requests before a merge: one pull request, with the newer commit, and it merges."""
    site.propose(NEW)
    site.propose(NEWEST, files=("a.py", "b.py"))
    (pull,) = site.pulls()
    text = pull["title"] + pull["body"]
    assert NEWEST[:12] in pull["title"] and NEWEST in pull["body"] and NEW[:12] not in text
    site.merge(1)
    assert site.content() == (NEWEST, ["a.py", "b.py"], "one\n")  # gone.py was removed upstream


def test_the_same_request_twice_is_no_failure(site):
    site.propose(NEW)
    site.propose(NEW)
    assert len(site.pulls()) == 1


def test_a_merge_while_the_tests_run_does_not_make_a_conflict(site):
    site.propose(NEW)
    site.propose(NEWEST, meanwhile=lambda: (site.merge(1), site.save("page.md", "two\n")))
    (pull,) = site.pulls()
    site.merge(pull["number"])
    assert site.content() == (NEWEST, ["a.py"], "two\n")


def test_after_a_merge_a_new_one_is_opened_on_the_same_branch(site):
    """The branch of the merged one is still there."""
    site.propose(NEW)
    site.merge(1)
    site.propose(NEWEST)
    (pull,) = site.pulls()
    assert (pull["number"], pull["head"]) == (2, site.pulls("merged")[0]["head"])


def test_nothing_is_proposed_when_the_default_branch_has_it(site):
    """Also when it came in while the tests ran."""
    site.propose(OLD, files=("a.py", "gone.py"))
    assert site.pulls() == []
    site.propose(NEW)
    assert "nothing to propose" in site.propose(NEW, meanwhile=lambda: site.merge(1))
    assert site.pulls() == []


def test_a_candidate_that_does_not_fit_the_newest_branch_is_not_proposed(site):
    """The rules of the site changed while the tests ran: the run fails, nothing is pushed."""
    refuse = "import sys\nsys.exit('not with these rules')\n"
    code, log = site.request(NEW, meanwhile=lambda: site.save("tools/sphinx_ext_vendor.py", refuse))
    assert code == 1 and "not with these rules" in log
    assert site.pulls() == [] and git(site.origin, "branch", "--list", "vendor/*") == ""


def test_a_pull_request_of_a_fork_is_never_touched(site):
    """Anyone can name a branch of a fork like ours."""
    site.propose(NEW)
    branch = site.pulls()[0]["head"].split(":")[1]
    fork = {
        "number": 1,
        "head": f"stranger:{branch}",
        "state": "open",
        "title": "mine",
        "body": "mine",
    }
    site.store.write_text(json.dumps([fork]), encoding="utf-8")
    site.propose(NEWEST)
    pulls = site.pulls()
    assert pulls[0] == fork
    assert pulls[1]["head"] == f"{OWNER}:{branch}"


def test_a_site_whose_default_branch_is_not_main(tmp_path, monkeypatch):
    """Everyone who starts from this template names the branch as they like."""
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    site = Site(tmp_path, default="trunk")
    site.propose(NEW)
    site.merge(1)
    assert site.content()[0] == NEW


def test_the_steps_left_out_are_there():
    names = [step.get("name") for step in STEPS]
    assert all(name in names for name in LEFT_OUT)
