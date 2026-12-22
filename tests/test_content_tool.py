# tests/test_content_tool.py
#
# SPDX-License-Identifier: BSD-3-Clause
"""tools/learn_content.py: validation, determinism, idempotent authoring, replay."""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from pathlib import Path

import pytest
from conftest import CONTENT, REPO, replay_seed, run_tool, strip_records


def tool(site: Path, *args: str):
    return run_tool(site, "tools/learn_content.py", *args)


def json_tree(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*.json"))}


def test_committed_content_validates():
    result = tool(REPO, "validate", "--json")
    assert result.returncode == 0, result.stderr


def test_seed_content_holds_what_it_should(repo_copy):
    result = tool(repo_copy, "validate", "--json")
    assert result.returncode == 0, result.stderr
    summary = json.loads(result.stdout)
    assert summary["subjects"] == {"problem": 1, "skill": 5, "source": 2, "topic": 2}
    assert summary["topic_prompts"] == 13


def test_materialization_is_deterministic_in_a_clean_room():
    result = tool(REPO, "materialize", "--check")
    assert result.returncode == 0, result.stderr
    assert "a second run changed nothing" in result.stdout


def test_seed_is_reproducible_by_replaying_its_publications(repo_copy):
    """AC8: structure + examples/publications/*.json give the same bytes every time."""
    content = repo_copy / CONTENT
    expected = json_tree(content)
    replay_seed(repo_copy)
    assert json_tree(content) == expected


def test_published_content_keeps_every_seed_record(repo_copy):
    """Readers add and extend; no publication removes a record or a section file."""
    seed = set(json_tree(repo_copy / CONTENT))
    assert seed - set(json_tree(REPO / CONTENT)) == set()


def test_the_seed_is_found_again_in_a_site_that_has_grown(repo_copy):
    """New records, sections and definitions do not change what these tests use."""
    content = repo_copy / CONTENT
    expected = json_tree(content)
    grown = tool(repo_copy, "new", "topic", "--title", "Cross-validation", "--summary", "S.")
    assert grown.returncode == 0, grown.stderr
    shutil.copytree(content / "skills" / "skill-check-reference", content / "skills" / "skill-new")
    record = next((content / "topics").glob("2*T*Z-*"))
    (record / "summary.json").write_text("{}", encoding="utf-8")
    replay_seed(repo_copy)
    assert json_tree(content) == expected


def test_new_record_is_idempotent_by_id(repo_copy):
    args = (
        "new",
        "topic",
        "--title",
        "Cross-validation",
        "--summary",
        "Estimate generalization.",
        "--domain",
        "machine-learning",
        "--created-at",
        "2026-12-15T00:00:00Z",
    )
    first = tool(repo_copy, *args)
    assert first.returncode == 0, first.stderr
    assert "record id: topic-cross-validation" in first.stdout
    snapshot = json_tree(repo_copy / CONTENT)
    second = tool(repo_copy, *args)
    assert second.returncode == 0 and "unchanged" in second.stdout
    assert json_tree(repo_copy / CONTENT) == snapshot
    clash = tool(
        repo_copy, "new", "topic", "--id", "topic-cross-validation", "--title", "Other title"
    )
    assert clash.returncode == 1 and "already exists" in clash.stderr
    assert tool(repo_copy, "validate").returncode == 0


def test_new_source_requires_url_and_metadata_review(repo_copy):
    no_url = tool(repo_copy, "new", "source", "--title", "Some docs")
    assert no_url.returncode == 1 and "--url" in no_url.stderr
    unreviewed = tool(
        repo_copy, "new", "source", "--title", "Some docs", "--url", "https://example.org/docs"
    )
    assert unreviewed.returncode == 1 and "--metadata-reviewed" in unreviewed.stderr
    ok = tool(
        repo_copy,
        "new",
        "source",
        "--title",
        "Some docs",
        "--url",
        "https://example.org/docs",
        "--metadata-reviewed",
        "--created-at",
        "2026-12-15T00:00:00Z",
    )
    assert ok.returncode == 0, ok.stderr


def test_cite_is_idempotent(repo_copy):
    args = (
        "cite",
        "--record",
        "topic-gaussian-processes",
        "--section",
        "summary",
        "--source",
        "source-sklearn-gaussian-processes",
        "--locator",
        "1.7. Gaussian Processes",
    )
    result = tool(repo_copy, *args)
    assert result.returncode == 0 and "unchanged" in result.stdout  # already cited in the seed
    new = tool(
        repo_copy,
        "cite",
        "--record",
        "topic-bayesian-regression",
        "--section",
        "summary",
        "--source",
        "source-sklearn-gaussian-processes",
        "--locator",
        "1.7.1 Gaussian Process Regression",
    )
    assert new.returncode == 0, new.stderr
    assert "wrote" in new.stdout
    assert tool(repo_copy, *new.args[2:]).stdout.startswith("unchanged")


def test_dry_run_changes_nothing(repo_copy):
    before = json_tree(repo_copy / CONTENT)
    result = tool(repo_copy, "new", "problem", "--title", "Open question", "--dry-run")
    assert result.returncode == 0 and "would write" in result.stdout
    assert json_tree(repo_copy / CONTENT) == before


def test_stale_publication_is_refused_without_writing(repo_copy):
    before = json_tree(repo_copy / CONTENT)
    first = repo_copy / "examples" / "publications" / "0001-create-seed-records.json"
    result = tool(repo_copy, "apply", str(first.relative_to(repo_copy)))  # already applied
    assert result.returncode == 1 and "base_revision" in result.stderr
    assert json_tree(repo_copy / CONTENT) == before


def test_apply_rejects_unknown_contracts(repo_copy, tmp_path):
    bogus = tmp_path / "bogus.json"
    bogus.write_text(json.dumps({"contract": "something.else"}), encoding="utf-8")
    result = tool(repo_copy, "apply", str(bogus))
    assert result.returncode == 1 and "unsupported contract" in result.stderr


def test_clean_removes_only_generated_rst(repo_copy):
    content = repo_copy / CONTENT
    assert tool(repo_copy, "materialize").returncode == 0
    handwritten = content / "notes.rst"
    handwritten.write_text("Notes\n=====\n", encoding="utf-8")
    json_before = json_tree(content)
    result = tool(repo_copy, "clean")
    assert result.returncode == 0, result.stderr
    assert handwritten.exists()
    assert [p.name for p in content.rglob("*.rst")] == ["notes.rst"]
    assert json_tree(content) == json_before


def test_commands_work_when_the_temp_dir_is_reached_through_a_symlink(repo_copy, tmp_path):
    """
    macOS keeps TMPDIR under ``/var``, a symlink to ``/private/var``.

    The extension refuses a content root with a symlinked ancestor, and the clean
    room and every publication stage a copy under the temp dir, so the tool must
    use the resolved temp root. This reproduces the macOS layout on any platform.
    """
    real = tmp_path / "real-tmp"
    real.mkdir()
    link = tmp_path / "link-tmp"
    try:
        link.symlink_to(real, target_is_directory=True)
    except OSError:
        pytest.skip("this platform cannot create a directory symlink here")
    env = {"TMPDIR": str(link), "TEMP": str(link), "TMP": str(link)}
    checked = run_tool(repo_copy, "tools/learn_content.py", "materialize", "--check", env=env)
    assert checked.returncode == 0, checked.stderr
    planned = run_tool(
        repo_copy, "tools/learn_content.py", "new", "problem", "--title", "Q", "--dry-run", env=env
    )
    assert planned.returncode == 0 and "would write" in planned.stdout, planned.stderr
    assert list(real.iterdir()) == []  # every staging directory was removed again


# --- the publication workflow's two entry points ---------------------------------


def _publication(repo: Path) -> Path:
    return sorted((repo / "examples" / "publications").glob("*.json"))[0]


def test_root_prints_the_content_root_relative_to_the_repository():
    result = tool(REPO, "root")
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == CONTENT.as_posix()


def test_root_follows_site_toml(repo_copy):
    site = repo_copy / "site.toml"
    site.write_text(
        site.read_text(encoding="utf-8").replace(
            'content_root = "learn-ai"', 'content_root = "knowledge"'
        ),
        encoding="utf-8",
    )
    (repo_copy / CONTENT).rename(repo_copy / "docs" / "knowledge")
    result = tool(repo_copy, "root")
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "docs/knowledge"


def test_apply_with_the_matching_request_id(repo_copy):
    publication = _publication(repo_copy)
    strip_records(repo_copy / CONTENT)
    request_id = hashlib.sha256(publication.read_bytes()).hexdigest()
    result = tool(repo_copy, "apply", str(publication), "--request-id", request_id)
    assert result.returncode == 0, result.stderr
    assert "wrote" in result.stdout


@pytest.mark.parametrize(
    ("request_id", "message"),
    [
        ("0" * 64, "do not match"),
        ("A" * 64, "64 lowercase hex"),
        ("abc", "64 lowercase hex"),
    ],
)
def test_apply_refuses_a_request_id_that_does_not_name_the_bytes(repo_copy, request_id, message):
    publication = _publication(repo_copy)
    strip_records(repo_copy / CONTENT)
    before = json_tree(repo_copy / CONTENT)
    result = tool(repo_copy, "apply", str(publication), "--request-id", request_id)
    assert result.returncode == 1
    assert message in result.stderr
    assert json_tree(repo_copy / CONTENT) == before  # nothing written


@pytest.mark.parametrize("size", [0, 60_001])
def test_apply_refuses_empty_or_oversized_requests(repo_copy, tmp_path, size):
    request = tmp_path / "request.json"
    request.write_bytes(b" " * size)
    request_id = hashlib.sha256(request.read_bytes()).hexdigest()
    result = tool(repo_copy, "apply", str(request), "--request-id", request_id)
    assert result.returncode == 1
    assert "empty or larger than" in result.stderr


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
def test_drift_reads_git_history_and_refuses_a_bad_revision(repo_copy):
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@t"]
    outside = tool(repo_copy, "drift", "--base-revision", "tree-" + "0" * 16)
    assert outside.returncode == 1 and "git" in outside.stderr  # no history, no guess
    for args in (["init", "-q", "-b", "main"], ["add", "-A"], ["commit", "-qm", "seed"]):
        subprocess.run([*git, *args], cwd=repo_copy, check=True, capture_output=True)
    revision = json.loads(tool(repo_copy, "validate", "--json").stdout)["revision"]
    current = tool(repo_copy, "drift", "--base-revision", revision)
    assert current.returncode == 0, current.stderr
    assert f"None: the catalog is still at `{revision}`" in current.stdout
    bad = tool(repo_copy, "drift", "--base-revision", "tree-abc")
    assert bad.returncode == 1 and "--base-revision" in bad.stderr
