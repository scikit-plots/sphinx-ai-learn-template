# noxfile.py
#
# SPDX-License-Identifier: BSD-3-Clause
"""
Task runner: one place for every command CI, Read the Docs and people run.

Run ``nox -l`` to list sessions, ``nox -s docs`` to build. Arguments after
``--`` are passed through, e.g. ``nox -s docs -- -D ai_learn_media=1``.
Each session gets its own virtual environment and its own output directory,
so the minimum and latest legs never share doctrees.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import nox

ROOT = Path(__file__).resolve().parent
DOCS = ROOT / "docs"
BUILD = DOCS / "_build"
MIN_PYTHON = "3.10"
#: Generated RST is derived from JSON at build time; the live server must not
#: rebuild again because the build itself wrote it (no rebuild loop).
LIVE_IGNORE = ("*/learn-ai/*.rst", "*/_build/*", "*.pyc", "*/.cache/*")

nox.options.default_venv_backend = "uv|virtualenv"
nox.options.sessions = ["lint", "tests", "docs"]
nox.options.reuse_existing_virtualenvs = True


def _sphinx(session: nox.Session, builder: str, out: Path, *extra: str) -> None:
    """Run one strict Sphinx build with an isolated doctree directory."""
    session.run(
        "python",
        "-m",
        "sphinx",
        "-b",
        builder,
        "-W",
        "--keep-going",
        "-j",
        "auto",
        "-d",
        str(out / ".doctrees"),
        str(DOCS),
        str(out / builder),
        *extra,
        *session.posargs,
    )


@nox.session
def docs(session: nox.Session) -> None:
    """Build the HTML site with warnings as errors (what CI and RTD enforce)."""
    session.install("-r", "requirements/docs.txt")
    _sphinx(session, "html", BUILD)


@nox.session(name="docs-themes")
def docs_themes(session: nox.Session) -> None:
    """Build once per supported theme (theme compatibility matrix)."""
    session.install("-r", "requirements/docs.txt", "-r", "requirements/themes.txt")
    for theme in ("pydata_sphinx_theme", "furo", "alabaster"):
        session.env["SPHINX_THEME"] = theme
        _sphinx(session, "html", BUILD / f"theme-{theme}")


@nox.session
def live(session: nox.Session) -> None:
    """Serve the site on http://127.0.0.1:8000 and rebuild on save."""
    session.install("-r", "requirements/dev.txt")
    ignores = [arg for pattern in LIVE_IGNORE for arg in ("--ignore", pattern)]
    session.run(
        "sphinx-autobuild",
        str(DOCS),
        str(BUILD / "live"),
        "--host",
        "127.0.0.1",
        "--port",
        "8000",
        "--watch",
        str(ROOT / "site.toml"),
        "--watch",
        str(ROOT / "vendor"),
        *ignores,
        *session.posargs,
    )


@nox.session
def tests(session: nox.Session) -> None:
    """Run the test suite on the current Python with the newest dependencies."""
    session.install(
        "-r",
        "requirements/dev.txt",
        "-r",
        "requirements/media.txt",
        "-r",
        "requirements/assistant.txt",
    )
    session.run("python", "-m", "pytest", *session.posargs)


@nox.session(name="tests-min", python=MIN_PYTHON)
def tests_min(session: nox.Session) -> None:
    """Run the test suite on the oldest supported Python and dependency floors."""
    session.install(
        "-r",
        "requirements/dev.txt",
        "-r",
        "requirements/media.txt",
        "-r",
        "requirements/assistant.txt",
        "-c",
        "requirements/constraints-min.txt",
    )
    session.run("python", "-m", "pytest", *session.posargs)


@nox.session
def lint(session: nox.Session) -> None:
    """Lint and format-check template-owned Python (vendor/ is upstream's)."""
    session.install("ruff>=0.6")
    session.run("ruff", "check", "tools", "tests", "docs/conf.py", "docs/_ext", "noxfile.py")
    session.run(
        "ruff", "format", "--check", "tools", "tests", "docs/conf.py", "docs/_ext", "noxfile.py"
    )


@nox.session(python=False)
def vendor(session: nox.Session) -> None:
    """Vendoring tool, e.g. ``nox -s vendor -- sync --upgrade`` (default: ``check``)."""
    args = session.posargs or ["check"]
    session.run("python", "tools/sphinx_ext_vendor.py", *args, external=True)


@nox.session
def content(session: nox.Session) -> None:
    """Validate canonical JSON and prove deterministic materialization."""
    session.install("-r", "requirements/docs.txt")
    session.run("python", "tools/learn_content.py", "validate")
    session.run("python", "tools/learn_content.py", "materialize", "--check")


@nox.session
def linkcheck(session: nox.Session) -> None:
    """Check external links (network; run on a schedule, not on every PR)."""
    session.install("-r", "requirements/docs.txt")
    session.run(
        "python",
        "-m",
        "sphinx",
        "-b",
        "linkcheck",
        "-d",
        str(BUILD / "linkcheck" / ".doctrees"),
        str(DOCS),
        str(BUILD / "linkcheck"),
        *session.posargs,
    )


@nox.session(python=False)
def clean(session: nox.Session) -> None:
    """Remove build output and extension-owned generated RST (never JSON)."""
    shutil.rmtree(BUILD, ignore_errors=True)
    session.run("python", "tools/learn_content.py", "clean", external=True)
