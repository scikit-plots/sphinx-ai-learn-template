# tests/conftest.py
#
# SPDX-License-Identifier: BSD-3-Clause
"""
Shared fixtures: an isolated copy of the repository and helpers to run tools.

Tests never write into the working tree. Anything that mutates files works on
``repo_copy`` (a copy under pytest's ``tmp_path``) and runs the tools in a
subprocess, exactly as a user would, so process-wide Sphinx/docutils state
cannot leak between tests.

The site grows: readers publish drafts, and the content of the repository
changes without a change to the code. ``repo_copy`` therefore holds the *seed*
content, rebuilt from its own publications, and a test may rely on it. A test
of the real content uses ``REPO`` and must allow for more than the seed.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))
sys.path.insert(0, str(REPO / "docs" / "_ext"))

#: A vendored file for tests that edit one by hand. AI Learn is what this site
#: is made of, so this file is always there; a helper that upstream shares
#: between its extensions can go with any update.
VENDORED_FILE = "_sphinx_ai_learn/__init__.py"

#: Never copied into test sandboxes (build output, caches, VCS metadata).
_SKIP = shutil.ignore_patterns(
    ".git",
    ".nox",
    ".venv",
    ".cache",
    "_build",
    "__pycache__",
    "*.pyc",
    ".pytest_cache",
    ".ruff_cache",
)


CONTENT = Path("docs") / "learn-ai"
RECORD_DIRS = ("topics", "sources", "open-problems", "videos", "whiteboards", "audios", "documents")
#: Definitions the seed starts with; its first publication names their revision.
SEED_DEFINITIONS = {
    "skills": {
        "skill-audit-evaluation",
        "skill-check-reference",
        "skill-compare-model-assumptions",
        "skill-trace-model-choice",
        "skill-validate-probabilities",
    },
    "topic-prompts": {
        "assumptions-evidence",
        "conceptual-simplification",
        "cross-domain-applications",
        "eli14",
        "evaluation-metrics",
        "feynman-explanation",
        "future-research",
        "glossary",
        "knowledge-gaps",
        "practical-applications",
        "prior-approach-comparison",
        "strengths-limitations",
        "three-pass-review",
    },
}


def strip_records(content: Path) -> None:
    """Remove every record and every definition that is not part of the seed."""
    for name in RECORD_DIRS:
        for record in (content / name).glob("2*T*Z-*"):
            shutil.rmtree(record)
    for name, seed in SEED_DEFINITIONS.items():
        for folder in (content / name).iterdir():
            if folder.is_dir() and folder.name not in seed:
                shutil.rmtree(folder)


def replay_seed(site: Path) -> None:
    """
    Rebuild the seed content of ``site`` from ``examples/publications``.

    A publication names the revision of the content that its author saw. The first
    one begins with the definitions of the seed and keeps the revision it names.
    What it creates is written by the vendored extension, with the extension's
    words for sections that are still empty. New words upstream give a new
    revision, so each later publication gets the revision that it really follows.
    """
    strip_records(site / CONTENT)
    revision = None
    for publication in sorted((site / "examples" / "publications").glob("*.json")):
        request = json.loads(publication.read_text(encoding="utf-8"))
        request["base_revision"] = revision or request["base_revision"]
        step = site / "examples" / "replay.json"
        step.write_text(json.dumps(request), encoding="utf-8")
        result = run_tool(site, "tools/learn_content.py", "apply", str(step.relative_to(site)))
        step.unlink()
        assert result.returncode == 0, result.stderr
        revision = json.loads(
            run_tool(site, "tools/learn_content.py", "validate", "--json").stdout
        )["revision"]


def pytest_collection_modifyitems(config, items):
    """Skip ``network`` tests unless ``RUN_NETWORK_TESTS=1`` is set."""
    if os.environ.get("RUN_NETWORK_TESTS") == "1":
        return
    skip = pytest.mark.skip(reason="network test; set RUN_NETWORK_TESTS=1 to run")
    for item in items:
        if "network" in item.keywords:
            item.add_marker(skip)


@pytest.fixture(scope="session")
def seed_site(tmp_path_factory) -> Path:
    """Return a copy of the repository with the seed content. Do not write to it."""
    target = tmp_path_factory.mktemp("seed") / "site"
    shutil.copytree(REPO, target, ignore=_SKIP)
    replay_seed(target)
    return target


@pytest.fixture
def repo_copy(tmp_path: Path, seed_site: Path) -> Path:
    """Return a private, writable copy of the repository with the seed content."""
    target = tmp_path / "site"
    shutil.copytree(seed_site, target, ignore=_SKIP)
    return target


def run_tool(cwd: Path, *args: str, env: dict | None = None) -> subprocess.CompletedProcess:
    """
    Run ``python <args>`` in ``cwd`` and capture text output.

    Parameters
    ----------
    cwd : pathlib.Path
        Working directory (usually a ``repo_copy``).
    *args : str
        Arguments after the interpreter, e.g. ``"tools/learn_content.py", "validate"``.
    env : dict, optional
        Extra environment variables.

    Returns
    -------
    subprocess.CompletedProcess
        With ``stdout``/``stderr`` as text; never raises on a non-zero exit.
    """
    # A developer's own overrides must not change what the tests exercise.
    full_env = {
        k: v for k, v in os.environ.items() if k not in {"SPHINX_EXT_SOURCE", "SPHINX_THEME"}
    }
    full_env["PYTHONDONTWRITEBYTECODE"] = "1"
    full_env.update(env or {})
    return subprocess.run(
        [sys.executable, *args],
        cwd=cwd,
        env=full_env,
        capture_output=True,
        text=True,
        check=False,
        timeout=600,
    )


def sphinx_build(
    site: Path, out: Path, *extra: str, env: dict | None = None
) -> subprocess.CompletedProcess:
    """Run a strict HTML build of ``site/docs`` into ``out``."""
    return run_tool(
        site,
        "-m",
        "sphinx",
        "-b",
        "html",
        "-W",
        "--keep-going",
        "-q",
        "-d",
        str(out / ".doctrees"),
        "docs",
        str(out / "html"),
        *extra,
        env=env,
    )
