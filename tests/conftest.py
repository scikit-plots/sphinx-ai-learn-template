# tests/conftest.py
#
# SPDX-License-Identifier: BSD-3-Clause
"""
Shared fixtures: an isolated copy of the repository and helpers to run tools.

Tests never write into the working tree. Anything that mutates files works on
``repo_copy`` (a copy under pytest's ``tmp_path``) and runs the tools in a
subprocess, exactly as a user would, so process-wide Sphinx/docutils state
cannot leak between tests.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))
sys.path.insert(0, str(REPO / "docs" / "_ext"))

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


def pytest_collection_modifyitems(config, items):
    """Skip ``network`` tests unless ``RUN_NETWORK_TESTS=1`` is set."""
    if os.environ.get("RUN_NETWORK_TESTS") == "1":
        return
    skip = pytest.mark.skip(reason="network test; set RUN_NETWORK_TESTS=1 to run")
    for item in items:
        if "network" in item.keywords:
            item.add_marker(skip)


@pytest.fixture
def repo_copy(tmp_path: Path) -> Path:
    """Return a private, writable copy of the repository."""
    target = tmp_path / "site"
    shutil.copytree(REPO, target, ignore=_SKIP)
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
