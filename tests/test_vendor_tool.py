# tests/test_vendor_tool.py
#
# SPDX-License-Identifier: BSD-3-Clause
"""Behaviour of tools/sphinx_ext_vendor.py on synthetic and real stacks."""

from __future__ import annotations

import json
import os
import sys
import textwrap
from pathlib import Path

import pytest
import sphinx_ext_vendor as sev
from conftest import REPO, run_tool

# ---------------------------------------------------------------------------
# A tiny synthetic upstream stack with every construct the scanner must handle
# ---------------------------------------------------------------------------

FILES = {
    "__init__.py": "SPHINX_EXT_STACK_API = 1\n_CORE = frozenset()\n",
    "_util.py": "from ._dep import VALUE\n",
    "_ext_setup.py": "from . import _CORE\n",
    "conftest.py": "from ...outside import thing\n",  # never vendored
    "meson.build": "# build file\n",  # never vendored
    "_dep/__init__.py": "VALUE = 1\nimport yaml\n",
    "_dep/data/style.css": ".x { color: red; }\n",
    "_entry/__init__.py": textwrap.dedent(
        """
        from importlib import import_module
        from typing import TYPE_CHECKING
        from .._util import VALUE
        if TYPE_CHECKING:
            from .._typing_only import T
        def setup(app):
            root = __package__.rsplit(".", 1)[0]
            import_module(root + "._ext_setup")
            app.setup_extension("sphinx_design")
            if app.config.media:
                app.setup_extension(root + "._optional")
            try:
                from .._soft import x
            except ImportError:
                x = None
        """
    ),
    "_entry/tests/test_entry.py": "import pytest\n",
    "_optional/__init__.py": "import requests\n",
    "_soft/__init__.py": "x = 1\n",
    "_typing_only/__init__.py": "T = int\n",
    "_unrelated/__init__.py": "import torch\n",
}


def make_stack(root: Path) -> Path:
    """Write the synthetic stack under ``root/_sphinx_ext`` and return it."""
    stack = root / "_sphinx_ext"
    for rel, text in FILES.items():
        path = stack / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return stack


def make_project(root: Path, **table) -> Path:
    """Write a pyproject.toml with a [tool.sphinx-ext-vendor] table."""
    defaults = {
        "upstream": "https://example.invalid/repo.git",
        "ref": "main",
        "entry": ["_entry"],
        "optional": [],
        "exclude-conditional": ["_optional", "_soft"],
    }
    defaults.update(table)
    lines = ["[tool.sphinx-ext-vendor]"]
    for key, value in defaults.items():
        lines.append(f"{key} = {json.dumps(value)}")
    path = root / "pyproject.toml"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


@pytest.fixture
def stack(tmp_path: Path) -> Path:
    return make_stack(tmp_path / "upstream")


# ---------------------------------------------------------------------------
# Scan
# ---------------------------------------------------------------------------


def test_units_exclude_tests_build_files_and_stack_conftest(stack):
    units = sev.discover_units(stack)
    assert set(units) == {
        "__init__",
        "_util",
        "_ext_setup",
        "_dep",
        "_entry",
        "_optional",
        "_soft",
        "_typing_only",
        "_unrelated",
    }
    assert "_entry/tests/test_entry.py" not in units["_entry"].files
    assert "_dep/data/style.css" in units["_dep"].files  # non-Python assets travel with their unit
    with_tests = sev.discover_units(stack, include_tests=True)
    assert "_entry/tests/test_entry.py" in with_tests["_entry"].files


def test_scan_classifies_edges_guards_and_externals(stack):
    scan = sev.scan_stack(stack)
    edges = {(e.source, e.target, e.guard) for e in scan.edges}
    assert ("_entry", "_util", None) in edges
    assert ("_entry", "_ext_setup", None) in edges  # root + "._ext_setup" via import_module
    assert ("_entry", "_optional", "app.config.media") in edges
    assert ("_entry", "_soft", "try/except ImportError") in edges
    assert not any(e.target == "_typing_only" for e in scan.edges)  # TYPE_CHECKING is never run
    assert ("_util", "_dep", None) in edges
    externals = {(x.source, x.name, x.kind) for x in scan.externals}
    assert ("_entry", "sphinx_design", "setup_extension") in externals
    assert ("_dep", "yaml", "import") in externals
    assert not any(x.name in {"importlib", "typing"} for x in scan.externals)  # stdlib ignored


def test_plan_requires_every_conditional_edge_to_be_declared(stack, tmp_path):
    config = sev.load_config(make_project(tmp_path, **{"exclude-conditional": ["_soft"]}))
    with pytest.raises(
        sev.VendorError, match=r"_entry/__init__.py:\d+: _entry -> _optional when app.config.media"
    ):
        sev.plan_closure(sev.scan_stack(stack), config)


def test_plan_closure_minimal_and_optional(stack, tmp_path):
    minimal = sev.plan_closure(sev.scan_stack(stack), sev.load_config(make_project(tmp_path)))
    assert minimal.units == ["__init__", "_dep", "_entry", "_ext_setup", "_util"]
    assert {e.target for e in minimal.excluded_conditional} == {"_optional", "_soft"}
    assert "conftest.py" not in minimal.files and "meson.build" not in minimal.files
    other = tmp_path / "other"
    other.mkdir()
    media = sev.plan_closure(
        sev.scan_stack(stack),
        sev.load_config(
            make_project(other, optional=["_optional"], **{"exclude-conditional": ["_soft"]})
        ),
    )
    assert "_optional" in media.units and "_unrelated" not in media.units


def test_unconditional_dependency_cannot_be_excluded(stack, tmp_path):
    config = sev.load_config(
        make_project(tmp_path, **{"exclude-conditional": ["_optional", "_soft", "_util"]})
    )
    with pytest.raises(sev.VendorError, match="needs '_util' unconditionally"):
        sev.plan_closure(sev.scan_stack(stack), config)


@pytest.mark.parametrize(
    ("table", "message"),
    [
        ({"entry": []}, "at least one unit"),
        ({"unknown-key": 1}, "unknown keys"),
        (
            {"optional": ["_optional"], "exclude-conditional": ["_optional"]},
            "both optional and excluded",
        ),
        ({"dest": "vendor/other"}, "must end with '_sphinx_ext'"),
        ({"dest": "../escape/_sphinx_ext"}, "relative POSIX path"),
        ({"entry": ["Bad-Name"]}, "invalid unit names"),
        ({"include-tests": "yes"}, "true or false"),
    ],
)
def test_config_validation_fails_closed(tmp_path, table, message):
    with pytest.raises(sev.VendorError, match=message):
        sev.load_config(make_project(tmp_path, **table))


# ---------------------------------------------------------------------------
# Sync / check
# ---------------------------------------------------------------------------


def _sync(project_dir: Path, stack: Path, *extra: str):
    return sev.main(
        [
            "sync",
            "--config",
            str(project_dir / "pyproject.toml"),
            "--source",
            str(stack),
            "--allow-unpinned",
            *extra,
        ]
    )


def test_sync_is_idempotent_and_writes_nothing_the_second_time(stack, tmp_path, capsys):
    make_project(tmp_path)
    assert _sync(tmp_path, stack) == 0
    dest = tmp_path / "vendor" / "_sphinx_ext"
    mtimes = {p: p.stat().st_mtime_ns for p in dest.rglob("*") if p.is_file()}
    lock_before = (tmp_path / "sphinx-ext.lock.json").read_bytes()
    capsys.readouterr()
    assert _sync(tmp_path, stack) == 0
    assert "wrote 0, removed 0" in capsys.readouterr().out
    assert {p: p.stat().st_mtime_ns for p in dest.rglob("*") if p.is_file()} == mtimes
    assert (tmp_path / "sphinx-ext.lock.json").read_bytes() == lock_before


def test_lock_is_deterministic_and_has_no_timestamps(stack, tmp_path):
    make_project(tmp_path)
    _sync(tmp_path, stack)
    raw = (tmp_path / "sphinx-ext.lock.json").read_text(encoding="utf-8")
    lock = json.loads(raw)
    assert raw == json.dumps(lock, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    assert lock["schema"] == sev.LOCK_SCHEMA
    assert lock["source"]["commit"] is None  # unpinned path source, recorded honestly
    # Exactly these keys: in particular no timestamp that would break idempotency.
    assert set(lock) == {
        "closure",
        "files",
        "profile",
        "requirements",
        "schema",
        "source",
        "tool_version",
        "tree_digest",
    }
    assert lock["requirements"]["imports"] == ["sphinx_design", "yaml"]
    assert lock["requirements"]["sphinx_extensions"] == ["sphinx_design"]
    assert lock["requirements"]["import_sites"]["yaml"] == ["_dep/__init__.py"]


def test_check_detects_modified_missing_unowned_and_tampered_lock(stack, tmp_path):
    make_project(tmp_path)
    _sync(tmp_path, stack)
    config = ["check", "--config", str(tmp_path / "pyproject.toml")]
    assert sev.main(config) == 0
    dest = tmp_path / "vendor" / "_sphinx_ext"
    (dest / "_util.py").write_text("tampered\n", encoding="utf-8")
    assert sev.main(config) == sev.EXIT_DRIFT
    _sync(tmp_path, stack)
    (dest / "_dep" / "data" / "style.css").unlink()
    assert sev.main(config) == sev.EXIT_DRIFT
    _sync(tmp_path, stack)
    (dest / "extra.py").write_text("x = 1\n", encoding="utf-8")
    assert sev.main(config) == sev.EXIT_DRIFT
    (dest / "extra.py").unlink()
    lock_path = tmp_path / "sphinx-ext.lock.json"
    lock = json.loads(lock_path.read_text(encoding="utf-8"))
    lock["files"]["_util.py"] = "sha256:" + "0" * 64
    lock_path.write_text(json.dumps(lock), encoding="utf-8")
    assert sev.main(config) == sev.EXIT_DRIFT


def test_byte_code_caches_are_not_drift(stack, tmp_path):
    make_project(tmp_path)
    _sync(tmp_path, stack)
    cache = tmp_path / "vendor" / "_sphinx_ext" / "__pycache__"
    cache.mkdir()
    (cache / "_util.cpython-312.pyc").write_bytes(b"\0")
    assert sev.main(["check", "--config", str(tmp_path / "pyproject.toml")]) == 0


def test_sync_refuses_unowned_files_unless_pruning(stack, tmp_path):
    make_project(tmp_path)
    _sync(tmp_path, stack)
    stray = tmp_path / "vendor" / "_sphinx_ext" / "my_patch.py"
    stray.write_text("hack = True\n", encoding="utf-8")
    assert _sync(tmp_path, stack) == sev.EXIT_ERROR
    assert stray.exists()
    assert _sync(tmp_path, stack, "--prune-unowned") == 0
    assert not stray.exists()


def test_changing_the_profile_prunes_owned_files(stack, tmp_path):
    make_project(tmp_path, optional=["_optional"], **{"exclude-conditional": ["_soft"]})
    _sync(tmp_path, stack)
    assert (tmp_path / "vendor" / "_sphinx_ext" / "_optional" / "__init__.py").exists()
    make_project(tmp_path)  # back to the minimal profile
    assert _sync(tmp_path, stack) == 0
    assert not (tmp_path / "vendor" / "_sphinx_ext" / "_optional").exists()
    assert sev.main(["check", "--config", str(tmp_path / "pyproject.toml")]) == 0


def test_check_reports_profile_drift_before_files(stack, tmp_path):
    make_project(tmp_path)
    _sync(tmp_path, stack)
    make_project(tmp_path, optional=["_optional"], **{"exclude-conditional": ["_soft"]})
    assert sev.main(["check", "--config", str(tmp_path / "pyproject.toml")]) == sev.EXIT_DRIFT


@pytest.mark.skipif(sys.platform == "win32", reason="symlinks need privileges on Windows")
def test_symlinks_in_the_source_are_rejected(stack, tmp_path):
    os.symlink(stack / "_util.py", stack / "_dep" / "link.py")
    make_project(tmp_path)
    assert _sync(tmp_path, stack) == sev.EXIT_ERROR


def test_unpinned_source_requires_explicit_consent(stack, tmp_path):
    make_project(tmp_path)
    code = sev.main(["sync", "--config", str(tmp_path / "pyproject.toml"), "--source", str(stack)])
    assert code == sev.EXIT_ERROR


# ---------------------------------------------------------------------------
# The repository's own vendored tree
# ---------------------------------------------------------------------------


def test_repository_vendored_tree_matches_its_lock():
    result = run_tool(REPO, "tools/sphinx_ext_vendor.py", "check")
    assert result.returncode == 0, result.stderr


def test_repository_lock_pins_a_commit_and_declares_absences():
    lock = json.loads((REPO / "sphinx-ext.lock.json").read_text(encoding="utf-8"))
    assert len(lock["source"]["commit"]) == 40 and not lock["source"]["dirty"]
    absent = {row["to"] for row in lock["closure"]["excluded_conditional"]}
    assert absent == {"_sphinx_ai_assistant", "_sphinx_gallery_grid", "_sphinxcontrib_youtube"}
    assert "_sphinx_ai_learn" in lock["closure"]["units"]


def test_vendored_stack_rescans_to_the_same_closure(tmp_path):
    """The vendored copy is itself a valid source: re-vendoring it is a no-op."""
    config = sev.load_config(REPO / "pyproject.toml")
    plan = sev.plan_closure(sev.scan_stack(REPO / "vendor" / "_sphinx_ext"), config)
    lock = json.loads((REPO / "sphinx-ext.lock.json").read_text(encoding="utf-8"))
    assert {rel: sev._sha256(data) for rel, data in plan.files.items()} == lock["files"]


@pytest.mark.network
def test_remote_fetch_reproduces_the_locked_tree(tmp_path):
    """Sparse-fetch the locked commit and verify the identical tree digest (AC4)."""
    for name in ("pyproject.toml", "sphinx-ext.lock.json"):
        (tmp_path / name).write_bytes((REPO / name).read_bytes())
    assert sev.main(["sync", "--config", str(tmp_path / "pyproject.toml")]) == 0
    ours = json.loads((tmp_path / "sphinx-ext.lock.json").read_text(encoding="utf-8"))
    theirs = json.loads((REPO / "sphinx-ext.lock.json").read_text(encoding="utf-8"))
    assert ours["tree_digest"] == theirs["tree_digest"]


def test_conditional_edge_is_satisfied_when_target_is_vendored_anyway(tmp_path):
    """An undeclared conditional edge is fine when another unit needs the target anyway."""
    stack = tmp_path / "up" / "_sphinx_ext"
    files = {
        "__init__.py": "",
        "_a/__init__.py": (
            "def setup(app):\n    if app.flag:\n        app.setup_extension(root + '._c')\n"
        ),
        "_b/__init__.py": "from .._c import x\n",
        "_c/__init__.py": "x = 1\n",
    }
    for rel, text in files.items():
        (stack / rel).parent.mkdir(parents=True, exist_ok=True)
        (stack / rel).write_text(text, encoding="utf-8")
    config = sev.load_config(
        make_project(tmp_path, entry=["_a", "_b"], **{"exclude-conditional": []})
    )
    plan = sev.plan_closure(sev.scan_stack(stack), config)
    assert plan.units == ["__init__", "_a", "_b", "_c"]
    only_a = tmp_path / "only_a"
    only_a.mkdir()
    with pytest.raises(sev.VendorError, match="undeclared conditional"):
        sev.plan_closure(
            sev.scan_stack(stack),
            sev.load_config(make_project(only_a, entry=["_a"], **{"exclude-conditional": []})),
        )
