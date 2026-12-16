# tests/test_site_config.py
#
# SPDX-License-Identifier: BSD-3-Clause
"""site.toml validation, stack resolution and the feature/member contract."""

from __future__ import annotations

from pathlib import Path

import learn_site
import pytest
import sphinx_ext_vendor as sev
from conftest import REPO

MINIMAL = 'schema = 1\n[project]\nname = "Demo"\n'


def write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "site.toml"
    path.write_text(text, encoding="utf-8")
    return path


def test_committed_site_toml_is_valid_and_uses_safe_defaults():
    site = learn_site.load_site_config(REPO / "site.toml", environ={})
    assert site.runtime == "none" and site.media is False  # static, no AI calls, no media
    assert site.stack_source == "vendored"
    assert site.theme == "pydata_sphinx_theme"
    assert site.site_id == "learn-hub"


def test_minimal_file_gets_documented_defaults(tmp_path):
    site = learn_site.load_site_config(write(tmp_path, MINIMAL), environ={})
    assert (site.author, site.content_root, site.explorer_search_variant) == (
        "Demo contributors",
        "learn-ai",
        "pill-overflow",
    )


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("schema = 2\n[project]\nname = 'x'\n", "schema must be 1"),
        (MINIMAL + "[ai_learn]\nruntme = 'none'\n", r"unknown key\(s\) in \[ai_learn\]"),
        (MINIMAL + "[extras]\n", "unknown top-level"),
        ("schema = 1\n[project]\nname = ''\n", "project.name is required"),
        (MINIMAL + "[ai_learn]\nsite_id = 'Has Spaces'\n", "site_id must match"),
        (MINIMAL + "[ai_learn]\nmedia = 'yes'\n", "media must be true or false"),
        (MINIMAL + "[ai_learn]\nruntime = 'cloud'\n", "runtime must be one of"),
        (MINIMAL + "[ai_learn]\ncontent_root = '../escape'\n", "content_root"),
        (MINIMAL + "[theme]\nname = 'sphinx_book_theme'\n", "not supported"),
        (
            "schema = 1\n[project]\nname = 'x'\nrepository_url = 'http://insecure.example'\n",
            "https://",
        ),
        (MINIMAL + "[stack]\nsource = 'relative/_sphinx_ext'\n", "absolute path"),
        ('schema = 1\n[project]\nname = "x\\u0007"\n', "control characters"),
    ],
)
def test_invalid_settings_fail_with_a_named_key(tmp_path, text, message):
    with pytest.raises(learn_site.SiteConfigError, match=message):
        learn_site.load_site_config(write(tmp_path, text), environ={})


def test_environment_overrides_theme_and_validates_it(tmp_path):
    path = write(tmp_path, MINIMAL)
    assert learn_site.load_site_config(path, environ={"SPHINX_THEME": "furo"}).theme == "furo"
    with pytest.raises(learn_site.SiteConfigError, match="not supported"):
        learn_site.load_site_config(path, environ={"SPHINX_THEME": "nope"})


def test_path_stack_source_must_be_a_real_stack(tmp_path):
    bogus = tmp_path / "_sphinx_ext"
    bogus.mkdir()
    with pytest.raises(learn_site.SiteConfigError, match="not a _sphinx_ext package"):
        learn_site.parse_stack_source(str(bogus))
    (bogus / "__init__.py").write_text("", encoding="utf-8")
    assert learn_site.parse_stack_source(str(bogus)) == ("path", bogus.resolve())


def test_resolve_vendored_stack_checks_the_api_handshake():
    stack = learn_site.resolve_stack(REPO, "vendored")
    assert (stack.source, stack.root, stack.api) == (
        "vendored",
        "_sphinx_ext",
        learn_site.REQUIRED_STACK_API,
    )
    assert stack.has("_sphinx_ai_learn") and not stack.has("_sphinx_ai_assistant")
    assert stack.module("_sphinx_ai_learn") == "_sphinx_ext._sphinx_ai_learn"


def test_missing_members_fail_with_instructions_for_the_source():
    stack = learn_site.resolve_stack(REPO, "vendored")
    learn_site.check_members(stack, media=False, runtime="none")
    with pytest.raises(learn_site.SiteConfigError, match="exclude-conditional"):
        learn_site.check_members(stack, media=True, runtime="none")
    with pytest.raises(learn_site.SiteConfigError, match="_sphinx_ai_assistant"):
        learn_site.check_members(stack, media=False, runtime="assistant")


def test_feature_table_equals_upstream_conditional_dependencies():
    """
    FEATURE_MEMBERS must name exactly the conditional members _sphinx_ai_learn loads.

    If upstream adds a new conditional ``setup_extension`` this fails, so the
    preflight table can never silently fall behind the vendored code.
    """
    import json  # noqa: PLC0415

    lock = json.loads((REPO / "sphinx-ext.lock.json").read_text(encoding="utf-8"))
    # Conditional members recorded as absent when the lock was computed from upstream...
    absent = {
        row["to"]
        for row in lock["closure"]["excluded_conditional"]
        if row["from"] == "_sphinx_ai_learn"
    }
    # ...plus conditional members that a profile chose to vendor.
    scan = sev.scan_stack(REPO / "vendor" / "_sphinx_ext")
    vendored = {e.target for e in scan.edges if e.source == "_sphinx_ai_learn" and e.conditional}
    template = {m for members in learn_site.FEATURE_MEMBERS.values() for m in members}
    assert template == absent | vendored


def test_vendored_tree_problems_is_clean_and_detects_edits(repo_copy):
    assert learn_site.vendored_tree_problems(REPO) == []
    target = repo_copy / "vendor" / "_sphinx_ext" / "_search_variant.py"
    target.write_text(target.read_text(encoding="utf-8") + "# edit\n", encoding="utf-8")
    assert learn_site.vendored_tree_problems(repo_copy) == ["modified: _search_variant.py"]
