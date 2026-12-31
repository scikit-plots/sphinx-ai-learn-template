# tests/test_docs_build.py
#
# SPDX-License-Identifier: BSD-3-Clause
"""Real Sphinx builds of a repository copy: output, determinism and preflight."""

from __future__ import annotations

import base64
import importlib.util
import json
import re
import textwrap
from pathlib import Path

import pytest
from conftest import VENDORED_FILE, run_tool, sphinx_build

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


def add_picture(site: Path) -> str:
    """Add one picture with the extension's own command; return its path in the store."""
    dot = (
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJg"
        "gg=="
    )
    (site / "dot.png").write_bytes(base64.b64decode(dot))
    result = run_tool(
        site,
        "-m",
        "_sphinx_ext._sphinx_ai_learn._media_cli",
        "add",
        "dot.png",
        "--root=docs/learn-ai",
        "--to=docs/_static/media",
        "--title=A dot",
        "--about=topic-gaussian-processes",
        "--alt=One dot",
        env={"PYTHONPATH": "vendor"},
    )
    assert result.returncode == 0, result.stdout + result.stderr
    (picture,) = (site / "docs/_static/media/image").rglob("*.png")
    return picture.relative_to(site / "docs/_static/media").as_posix()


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
        "learn-ai/media/index.html",
        "guide/index.html",
    ):
        assert (html / page).is_file(), page
    # The first page leads to one page of all media, and that one to the list and the form of each.
    first = (html / "learn-ai/index.html").read_text(encoding="utf-8")
    media = (html / "learn-ai/media/index.html").read_text(encoding="utf-8")
    assert 'href="media/index.html"' in first
    for kind in ("whiteboards", "videos", "audios", "documents"):
        assert f'href="../{kind}/index.html"' in media, kind
        assert f'href="../{kind}/new.html"' in media, kind
    # Same public route as the upstream site for the same record identity.
    assert (html / "learn-ai/topics/20260919T121000Z-3034d9c9e8aa7e29/index.html").is_file()
    manifest = json.loads((html / "build-manifest.json").read_text(encoding="utf-8"))
    assert manifest["stack"]["source"] == "vendored"
    assert len(manifest["stack"]["locked_commit"]) == 40
    assert manifest["content_revision"].startswith("tree-")
    assert "_sphinx_ext._sphinx_ai_learn" in manifest["extensions"]
    assert not any((html / "_sources").rglob("*.txt"))  # generated RST is not republished


def test_the_search_pages_of_site_toml_are_on_the_pages(repo_copy, tmp_path):
    """Each record page has the links with its own title, and a mistake stops the build."""
    settings = repo_copy / "site.toml"
    text = settings.read_text(encoding="utf-8")
    line = '"Zoo" = "https://zoo.example/?q={title}&in=all"\n'
    settings.write_text(text.replace("[look_further]\n", "[look_further]\n" + line), "utf-8")
    result = sphinx_build(repo_copy, tmp_path / "right")
    assert result.returncode == 0, result.stdout + result.stderr
    topics = tmp_path / "right/html/learn-ai/topics"
    links = [
        re.search(r'href="https://zoo\.example/\?q=([^"&]+)&amp;in=all"', page.read_text("utf-8"))
        for page in topics.glob("2*/index.html")
    ]
    assert links and all(links)
    assert "{title}" not in {link[1] for link in links}

    settings.write_text(
        text.replace("[look_further]\n", '[look_further]\n"Zoo" = "zoo"\n'), "utf-8"
    )
    result = sphinx_build(repo_copy, tmp_path / "wrong")
    assert result.returncode != 0
    assert "site.toml: [look_further] 'Zoo': the address needs {title} once" in result.stderr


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


@pytest.mark.parametrize(
    ("old", "new", "address"),
    [
        (
            'repository_url = ""',
            'repository_url = "https://github.com/lab/course"',
            "https://raw.githubusercontent.com/lab/course-image/main/{path}",
        ),
        ('# image = "/_static/media"', 'image = "/_static/media"', "/_images/{name}"),
    ],
    ids=["named after the repository", "a folder of this site"],
)
def test_a_stored_picture_is_shown_from_its_place(repo_copy, tmp_path, old, new, address):
    set_site_option(repo_copy, old, new)
    picture = add_picture(repo_copy)
    result = sphinx_build(repo_copy, tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    shown = address.format(path=picture, name=Path(picture).name)
    page = tmp_path / "html" / "learn-ai" / "whiteboards" / "index.html"
    assert shown in page.read_text(encoding="utf-8")


def test_a_stored_picture_without_a_place_fails_with_guidance(repo_copy, tmp_path):
    add_picture(repo_copy)
    result = sphinx_build(repo_copy, tmp_path)
    assert result.returncode != 0
    assert "does not say where these files are kept" in result.stdout + result.stderr


def test_media_on_without_media_members_fails_with_guidance(repo_copy, tmp_path):
    set_site_option(repo_copy, "media = false", "media = true")
    result = sphinx_build(repo_copy, tmp_path)
    assert result.returncode != 0
    assert "move them from `exclude-conditional` to `optional`" in result.stdout + result.stderr


def test_hand_edited_vendor_file_fails_the_strict_build(repo_copy, tmp_path):
    target = repo_copy / "vendor" / "_sphinx_ext" / VENDORED_FILE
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


def use_assistant_profile(site: Path) -> None:
    """Vendor the assistant profile at the locked commit and turn its runtime on."""
    if any(importlib.util.find_spec(name) is None for name in ("bs4", "markdownify")):
        pytest.skip("assistant profile needs requirements/assistant.txt")
    pyproject = site / "pyproject.toml"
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
    synced = run_tool(site, "tools/sphinx_ext_vendor.py", "sync")
    assert synced.returncode == 0, synced.stderr
    set_site_option(site, 'runtime = "none"', 'runtime = "assistant"')


@pytest.mark.network
def test_assistant_profile_vendors_and_builds_its_markdown(repo_copy, tmp_path):
    """Switch to the assistant profile, re-vendor the locked commit, build strictly."""
    use_assistant_profile(repo_copy)
    result = sphinx_build(repo_copy, tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    html = tmp_path / "html"
    assert (html / "index.md").is_file() and (html / "llms.txt").is_file()


@pytest.mark.network
def test_build_time_proxy_reaches_the_pages_and_keys_reach_nothing(repo_copy, tmp_path):
    """
    ``AI_PROXY_BASE`` points every assistant page at the proxy.

    Provider credentials present in the build environment (as on a careless
    Read the Docs or CI setup) appear in no output file of any type.
    """
    use_assistant_profile(repo_copy)
    secrets = {
        name: f"SENTINEL-{index}"
        for index, name in enumerate(
            ("NEBIUS_API_KEY", "BACKEND_AUTH_TOKEN", "HF_TOKEN", "OPENAI_API_KEY")
        )
    }
    env = {"AI_PROXY_BASE": "https://me-proxy.hf.space/", **secrets}
    result = sphinx_build(repo_copy, tmp_path, env=env)
    assert result.returncode == 0, result.stdout + result.stderr
    html = tmp_path / "html"
    chat = "https://me-proxy.hf.space/v1/chat/completions"
    topic = next((html / "learn-ai" / "topics").glob("*/index.html"))
    for page in (html / "index.html", topic):
        text = page.read_text(encoding="utf-8")
        # With no listed models the build leaves the stub entries to the
        # browser, which adds them for panelApiUrl when panelStubModels is on
        # (DESIGN.md F11); both values must therefore be on every page.
        assert f'"panelApiUrl":"{chat}"' in text and '"panelStubModels":true' in text, page
    leaked = [
        path.relative_to(html)
        for path in html.rglob("*")
        if path.is_file() and b"SENTINEL-" in path.read_bytes()
    ]
    assert leaked == []


def test_endpoint_runtime_builds_from_the_vendored_stack_without_keys(repo_copy, tmp_path):
    """
    ``runtime = "endpoint"`` needs no extra member: the studios reach the proxy.

    The proxy URL from the build environment is on the Learn pages; provider
    credentials present in the same environment appear in no output file.
    """
    set_site_option(repo_copy, 'runtime = "none"', 'runtime = "endpoint"')
    env = {
        "AI_PROXY_BASE": "https://me-proxy.hf.space/",
        "NEBIUS_API_KEY": "SENTINEL-0",
        "BACKEND_AUTH_TOKEN": "SENTINEL-1",
    }
    result = sphinx_build(repo_copy, tmp_path, env=env)
    assert result.returncode == 0, result.stdout + result.stderr
    html = tmp_path / "html"
    topic = next((html / "learn-ai" / "topics").glob("*/index.html"))
    text = topic.read_text(encoding="utf-8")
    assert '"base":"https://me-proxy.hf.space"' in text
    assert text.index("AI_LEARN_ENDPOINT_CONFIG") < text.index("endpoint-runtime.js")
    assert "ai-assistant.js" not in text
    assert (html / "_static" / "endpoint-runtime.js").is_file()
    leaked = [
        path.relative_to(html)
        for path in html.rglob("*")
        if path.is_file() and b"SENTINEL-" in path.read_bytes()
    ]
    assert leaked == []


def test_models_page_lists_the_configuration(repo_copy, tmp_path):
    """The guide's Models page is built from site.toml; with a runtime it adds a live slot."""
    result = sphinx_build(repo_copy, tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    page = (tmp_path / "html" / "guide" / "models.html").read_text(encoding="utf-8")
    assert "learn-models-config" in page and "this site makes no AI requests" in page
    assert "data-learn-models-live" not in page
    set_site_option(repo_copy, 'runtime = "none"', 'runtime = "endpoint"')
    result = sphinx_build(
        repo_copy, tmp_path / "endpoint", env={"AI_PROXY_BASE": "https://p.example.org"}
    )
    assert result.returncode == 0, result.stdout + result.stderr
    page = (tmp_path / "endpoint" / "html" / "guide" / "models.html").read_text(encoding="utf-8")
    assert "the text models the proxy advertises" in page
    assert 'data-learn-models-live=""' in page and "models-page.js" in page
