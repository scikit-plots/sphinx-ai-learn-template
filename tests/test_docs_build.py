# tests/test_docs_build.py
#
# SPDX-License-Identifier: BSD-3-Clause
"""Real Sphinx builds of a repository copy: output, determinism and preflight."""

from __future__ import annotations

import importlib.util
import json
import textwrap
from pathlib import Path

import pytest
from conftest import run_tool, sphinx_build

pytestmark = pytest.mark.build


def add_youtube_video(site: Path) -> None:
    """Add one video record with YouTube media through the extension's own projector."""
    code = textwrap.dedent(
        """
        import sys
        from pathlib import Path
        sys.path.insert(0, "vendor")
        from _sphinx_ext._sphinx_ai_learn import _materialize as m
        root = Path("docs/learn-ai")
        tree = m.load_content_tree(root)
        subject = {
            "id": "video-demo", "kind": "video", "title": "Demo",
            "created_at": "2026-12-01T00:00:00Z", "domains": [], "related": [],
            "sections": [], "url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            "media": {"youtube_id": "dQw4w9WgXcQ"},
        }
        for rel, raw in m.canonical_record_json_files(subject, tree.prompts, tree.skills).items():
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_bytes(raw)
        """
    )
    result = run_tool(site, "-c", code)
    assert result.returncode == 0, result.stderr


def set_site_option(site: Path, old: str, new: str) -> None:
    path = site / "site.toml"
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new), encoding="utf-8")


def test_strict_build_produces_the_site_and_a_manifest(repo_copy, tmp_path):
    result = sphinx_build(repo_copy, tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    html = tmp_path / "html"
    for page in (
        "index.html",
        "learn-ai/index.html",
        "learn-ai/topics/index.html",
        "guide/index.html",
    ):
        assert (html / page).is_file(), page
    # Same public route as the upstream site for the same record identity.
    assert (html / "learn-ai/topics/20260919T121000Z-3034d9c9e8aa7e29/index.html").is_file()
    manifest = json.loads((html / "build-manifest.json").read_text(encoding="utf-8"))
    assert manifest["stack"]["source"] == "vendored"
    assert len(manifest["stack"]["locked_commit"]) == 40
    assert manifest["content_revision"].startswith("tree-")
    assert "_sphinx_ext._sphinx_ai_learn" in manifest["extensions"]
    assert not any((html / "_sources").rglob("*.txt"))  # generated RST is not republished


def test_serial_and_parallel_builds_are_byte_identical(repo_copy, tmp_path):
    """AC5: the extension's parallel-safe claim, checked on real output."""
    serial = sphinx_build(repo_copy, tmp_path / "serial", "-j", "1")
    parallel = sphinx_build(repo_copy, tmp_path / "parallel", "-j", "4")
    assert serial.returncode == parallel.returncode == 0, serial.stderr + parallel.stderr

    def files(root: Path) -> dict[str, bytes]:
        return {
            p.relative_to(root).as_posix(): p.read_bytes()
            for p in sorted(root.rglob("*"))
            if p.is_file()
        }

    assert files(tmp_path / "serial" / "html") == files(tmp_path / "parallel" / "html")


def test_incremental_rebuild_rewrites_nothing(repo_copy, tmp_path):
    assert sphinx_build(repo_copy, tmp_path).returncode == 0
    second = run_tool(
        repo_copy,
        "-m",
        "sphinx",
        "-b",
        "html",
        "-W",
        "-d",
        str(tmp_path / ".doctrees"),
        "docs",
        str(tmp_path / "html"),
    )
    assert second.returncode == 0, second.stderr
    assert "(0 changed)" in second.stdout
    assert "0 added, 0 changed, 0 removed" in second.stdout


def test_youtube_media_with_media_off_fails_with_guidance(repo_copy, tmp_path):
    add_youtube_video(repo_copy)
    result = sphinx_build(repo_copy, tmp_path)
    assert result.returncode != 0
    assert "embed YouTube media but ai_learn_media is false" in result.stdout + result.stderr


def test_media_on_without_media_members_fails_with_guidance(repo_copy, tmp_path):
    set_site_option(repo_copy, "media = false", "media = true")
    result = sphinx_build(repo_copy, tmp_path)
    assert result.returncode != 0
    assert "move them from `exclude-conditional` to `optional`" in result.stdout + result.stderr


def test_hand_edited_vendor_file_fails_the_strict_build(repo_copy, tmp_path):
    target = repo_copy / "vendor" / "_sphinx_ext" / "_search_variant.py"
    target.write_text(target.read_text(encoding="utf-8") + "# local patch\n", encoding="utf-8")
    result = sphinx_build(repo_copy, tmp_path)
    assert result.returncode != 0
    # The message, not the "[learn_site.vendored_tree]" suffix: Sphinx < 8 does
    # not print warning types by default (show_warning_types).
    assert "vendored _sphinx_ext differs from sphinx-ext.lock.json" in result.stdout + result.stderr


@pytest.mark.parametrize("theme", ["pydata_sphinx_theme", "furo", "alabaster"])
def test_every_supported_theme_builds_strictly(repo_copy, tmp_path, theme):
    module = {
        "pydata_sphinx_theme": "pydata_sphinx_theme",
        "furo": "furo",
        "alabaster": "alabaster",
    }[theme]
    if importlib.util.find_spec(module) is None:
        pytest.skip(f"{theme} is not installed (requirements/themes.txt)")
    result = sphinx_build(repo_copy, tmp_path, env={"SPHINX_THEME": theme})
    assert result.returncode == 0, result.stdout + result.stderr
    manifest = json.loads((tmp_path / "html" / "build-manifest.json").read_text(encoding="utf-8"))
    assert manifest["theme"] == theme


def test_unknown_site_key_stops_the_build(repo_copy, tmp_path):
    set_site_option(repo_copy, 'runtime = "none"', 'runtme = "none"')
    result = sphinx_build(repo_copy, tmp_path)
    assert result.returncode != 0
    assert "unknown key(s) in [ai_learn]" in result.stdout + result.stderr


@pytest.mark.network
def test_media_profile_vendors_and_builds_youtube_records(repo_copy, tmp_path):
    """Switch to the media profile, re-vendor the locked commit, embed a video."""
    if importlib.util.find_spec("yaml") is None:
        pytest.skip("media profile needs requirements/media.txt")
    pyproject = repo_copy / "pyproject.toml"
    text = pyproject.read_text(encoding="utf-8")
    minimal = (
        "optional = []\n"
        "exclude-conditional = [\n"
        '  "_sphinx_ai_assistant",\n  "_sphinx_feedback",\n'
        '  "_sphinx_gallery_grid",\n  "_sphinxcontrib_youtube",\n]'
    )
    media = (
        'optional = ["_sphinx_gallery_grid", "_sphinxcontrib_youtube"]\n'
        'exclude-conditional = ["_sphinx_ai_assistant", "_sphinx_feedback"]'
    )
    assert minimal in text
    pyproject.write_text(text.replace(minimal, media), encoding="utf-8")
    synced = run_tool(repo_copy, "tools/sphinx_ext_vendor.py", "sync")
    assert synced.returncode == 0, synced.stderr
    set_site_option(repo_copy, "media = false", "media = true")
    add_youtube_video(repo_copy)
    result = sphinx_build(repo_copy, tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "youtube" in (tmp_path / "html" / "learn-ai" / "videos" / "index.html").read_text(
        encoding="utf-8"
    )


@pytest.mark.network
def test_assistant_profile_vendors_and_builds_its_markdown(repo_copy, tmp_path):
    """Switch to the assistant profile, re-vendor the locked commit, build strictly."""
    if any(importlib.util.find_spec(name) is None for name in ("bs4", "markdownify")):
        pytest.skip("assistant profile needs requirements/assistant.txt")
    pyproject = repo_copy / "pyproject.toml"
    text = pyproject.read_text(encoding="utf-8")
    minimal = (
        "optional = []\n"
        "exclude-conditional = [\n"
        '  "_sphinx_ai_assistant",\n  "_sphinx_feedback",\n'
        '  "_sphinx_gallery_grid",\n  "_sphinxcontrib_youtube",\n]'
    )
    assistant = (
        'optional = ["_sphinx_ai_assistant"]\n'
        "exclude-conditional = [\n"
        '  "_sphinx_feedback",\n  "_sphinx_gallery_grid",\n  "_sphinxcontrib_youtube",\n]'
    )
    assert minimal in text
    pyproject.write_text(text.replace(minimal, assistant), encoding="utf-8")
    synced = run_tool(repo_copy, "tools/sphinx_ext_vendor.py", "sync")
    assert synced.returncode == 0, synced.stderr
    set_site_option(repo_copy, 'runtime = "none"', 'runtime = "assistant"')
    result = sphinx_build(repo_copy, tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    html = tmp_path / "html"
    assert (html / "index.md").is_file() and (html / "llms.txt").is_file()
