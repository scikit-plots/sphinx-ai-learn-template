# tests/test_site_config.py
#
# SPDX-License-Identifier: BSD-3-Clause
"""site.toml validation, stack resolution and the feature/member contract."""

from __future__ import annotations

import dataclasses
import importlib
import re
from pathlib import Path

import learn_site
import pytest
import sphinx_ext_vendor as sev
from conftest import REPO, VENDORED_FILE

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
        (
            MINIMAL + "[ai_learn]\nyoutube_subscribe_url = ''\n",
            r"\['youtube_subscribe_url'\]\. Correct the name or remove the key",
        ),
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
        (MINIMAL + "[media_store]\npicture = 'github'\n", r"unknown key\(s\) in \[media_store\]"),
        (MINIMAL + "[media_store]\nimage = true\n", "media_store.image must be a place"),
        (MINIMAL + "[media_store]\nimage = []\n", "media_store.image must be a place"),
        ("look_further = 'https://example.org'\n" + MINIMAL, r"\[look_further\] must be a table"),
        (MINIMAL + "[stack]\nsource = 'relative/_sphinx_ext'\n", "absolute path"),
        ('schema = 1\n[project]\nname = "x\\u0007"\n', "control characters"),
    ],
)
def test_invalid_settings_fail_with_a_named_key(tmp_path, text, message):
    with pytest.raises(learn_site.SiteConfigError, match=message):
        learn_site.load_site_config(write(tmp_path, text), environ={})


def extension_stores():
    """Return the module of the vendored extension that reads the places."""
    stack = learn_site.resolve_stack(REPO, "vendored")
    return importlib.import_module(stack.module("_sphinx_ai_learn") + "._stores")


def test_places_of_media_files_follow_from_the_repository(tmp_path):
    named = MINIMAL + 'repository_url = "https://github.com/lab/course"\n'
    places = "[media_store]\nimage = '/_static/media'\naudio = ['github', 'huggingface']\n"

    def store(text):
        return learn_site.load_site_config(write(tmp_path, text), environ={}).media_store

    assert store(MINIMAL) == {}
    assert store(named) == {"site": "https://github.com/lab/course"}
    assert store(named + places) == {
        "site": "https://github.com/lab/course",
        "image": ["/_static/media"],
        "audio": ["github", "huggingface"],
    }
    assert store(MINIMAL + places) == {
        "image": ["/_static/media"],
        "audio": ["github", "huggingface"],
    }


@pytest.mark.parametrize(
    ("url", "image"),
    [
        ("https://github.com/lab/course", "lab/course-image"),
        ("https://github.com/lab/course/", "lab/course-image"),
        ("https://github.com/lab/course.git", "lab/course-image"),
        ("https://gitlab.com/lab/course", "lab/course-image"),
        ("https://codeberg.org/lab/course", "lab/course-image"),
        # No store follows from these, and a site without stored files must still build.
        ("https://github.com/lab", None),
        ("https://gitlab.com/lab/group/course", None),
        ("https://git.example.org/lab/course", None),
        ("https://example.org", None),
        ("https://github.com/lab/course?tab=readme", None),
    ],
)
def test_every_repository_url_gives_a_setting_that_the_extension_reads(tmp_path, url, image):
    text = MINIMAL + f'repository_url = "{url}"\n'
    site = learn_site.load_site_config(write(tmp_path, text), environ={})
    stores = extension_stores().media_stores(site.media_store)
    assert (stores["image"][0].repository if stores else None) == image


def test_media_kinds_are_those_of_the_extension():
    assert set(learn_site.MEDIA_KINDS) == set(extension_stores().KINDS)


def look_further(tmp_path: Path, table: str) -> dict:
    """Read a table ``[look_further]`` and ask the extension, as ``docs/conf.py`` does."""
    site = learn_site.load_site_config(write(tmp_path, MINIMAL + "[look_further]\n" + table), {})
    learn_site.check_look_further(learn_site.resolve_stack(REPO, "vendored"), site.look_further)
    return dict(site.look_further)


def test_a_site_names_its_search_pages_in_its_own_order(tmp_path):
    table = (
        '"Zoo" = "https://zoo.example/?q={title}"\n'
        '"Büchersuche" = "https://b.example/{title}"\n'
        'Atlas = "https://a.example/s#{title}"\n'
    )
    assert list(look_further(tmp_path, table)) == ["Zoo", "Büchersuche", "Atlas"]
    assert look_further(tmp_path, "") == {}
    # The example of the file itself works once its owner takes the "# " away.
    text = (REPO / "site.toml").read_text(encoding="utf-8")
    example = next(line[2:] for line in text.splitlines() if '" = "https' in line)
    assert list(look_further(tmp_path, example)) == ["Wikipedia"]


@pytest.mark.parametrize(
    ("table", "message"),
    [
        ('"Zoo" = "http://zoo.example/?q={title}"', "'Zoo': the address must begin with https://"),
        ('"Zoo" = "https://zoo.example/"', "'Zoo': the address needs {title} once"),
        ('"Zoo" = "https://{title}.example/"', "'Zoo': .*{title} comes after it"),
        ('"Zoo" = "https://me:word@zoo.example/{title}"', "'Zoo': .*user name or a password"),
        ('"Zoo" = 3', "'Zoo': the address must be plain characters"),
        # A name with a point and no quotation marks is a table in TOML.
        ('zoo.example = "https://zoo.example/{title}"', "'zoo': the address must be plain"),
        ('"" = "https://zoo.example/{title}"', "must be a name of 1 to"),
        ("\n".join(f'"{n}" = "https://z.example/{{title}}"' for n in range(13)), "12 is the most"),
    ],
)
def test_a_wrong_search_page_is_named_with_the_file_to_edit(tmp_path, table, message):
    with pytest.raises(
        learn_site.SiteConfigError, match=rf"^site\.toml: \[look_further\] .*{message}"
    ):
        look_further(tmp_path, table)


def test_search_pages_need_a_stack_that_has_them(tmp_path):
    """An older one would ignore the setting, and the links would be missing without a word."""
    (tmp_path / "_sphinx_ai_learn").mkdir()
    old = learn_site.Stack("installed", "old", tmp_path, 1)
    learn_site.check_look_further(old, {})
    with pytest.raises(learn_site.SiteConfigError, match="newer than the installed stack"):
        learn_site.check_look_further(old, {"Zoo": "https://zoo.example/{title}"})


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


def _requirement_lines(path: Path) -> list[str]:
    """Return the requirement lines of a file, without comments and ``-r`` includes."""
    lines = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if line and not line.startswith("-r"):
            lines.append(line)
    return lines


@pytest.mark.parametrize("profile", sorted(learn_site.FEATURE_MEMBERS))
def test_each_profile_has_a_requirements_file_with_tested_floors(profile):
    """
    ``requirements/<profile>.txt`` installs exactly the profile's packages.

    Every package has a lower bound, and ``constraints-min.txt`` pins a version
    inside that range, so the oldest-dependency CI job really builds with it.
    """
    from packaging.requirements import Requirement  # noqa: PLC0415

    path = REPO / "requirements" / f"{profile}.txt"
    assert path.is_file(), f"profile {profile!r} has no {path.name}"
    assert "-r docs.txt" in path.read_text(encoding="utf-8")
    declared = {
        Requirement(line).name.lower(): Requirement(line) for line in _requirement_lines(path)
    }
    expected = {distribution for distribution, _ in learn_site.FEATURE_REQUIREMENTS[profile]}
    assert set(declared) == expected
    pins = {
        Requirement(line).name.lower(): Requirement(line)
        for line in _requirement_lines(REPO / "requirements" / "constraints-min.txt")
    }
    for name, requirement in declared.items():
        assert any(spec.operator in (">=", "~=") for spec in requirement.specifier), name
        (pin,) = list(pins[name].specifier)
        assert pin.operator == "==" and pin.version in requirement.specifier, name


def test_missing_profile_packages_fail_with_the_requirements_file():
    absent = {"markdownify"}

    def find_spec(module):
        return None if module in absent else object()

    learn_site.check_requirements(media=False, runtime="none", find_spec=lambda _: None)
    learn_site.check_requirements(media=True, runtime="none", find_spec=find_spec)
    with pytest.raises(
        learn_site.SiteConfigError, match=r"\['markdownify'\].*requirements/assistant\.txt"
    ):
        learn_site.check_requirements(media=False, runtime="assistant", find_spec=find_spec)
    absent = {"yaml", "bs4"}
    with pytest.raises(learn_site.SiteConfigError, match=r"media profile needs \['pyyaml'\]"):
        learn_site.check_requirements(media=True, runtime="assistant", find_spec=find_spec)


def test_vendored_tree_problems_is_clean_and_detects_edits(repo_copy):
    assert learn_site.vendored_tree_problems(REPO) == []
    target = repo_copy / "vendor" / "_sphinx_ext" / VENDORED_FILE
    target.write_text(target.read_text(encoding="utf-8") + "# edit\n", encoding="utf-8")
    assert learn_site.vendored_tree_problems(repo_copy) == [f"modified: {VENDORED_FILE}"]


# ---------------------------------------------------------------------------
# [endpoint]: a public proxy URL only; keys stay on the proxy
# ---------------------------------------------------------------------------

ASSISTANT = MINIMAL + "[ai_learn]\nruntime = 'assistant'\n"


def test_committed_site_has_no_endpoint():
    site = learn_site.load_site_config(REPO / "site.toml", environ={})
    assert site.endpoint == learn_site.Endpoint(base="", models=(), stub_models=True, source="")


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("https://Me-Proxy.HF.space/", "https://me-proxy.hf.space"),
        ("https://proxy.example.org/ai/", "https://proxy.example.org/ai"),
        ("http://127.0.0.1:7860", "http://127.0.0.1:7860"),
        ("http://localhost:7860/", "http://localhost:7860"),
        ("http://[::1]:7860", "http://[::1]:7860"),
    ],
)
def test_endpoint_base_is_normalised(tmp_path, value, expected):
    path = write(tmp_path, ASSISTANT + f"[endpoint]\nbase = '{value}'\n")
    endpoint = learn_site.load_site_config(path, environ={}).endpoint
    assert (endpoint.base, endpoint.source) == (expected, "site.toml")


@pytest.mark.parametrize(
    ("endpoint", "message"),
    [
        ("base = 'http://proxy.example.org'", "https://"),
        ("base = 'ftp://proxy.example.org'", "https://"),
        ("base = 'https://user:SECRET@proxy.example.org'", "must not carry credentials"),
        ("base = 'https://proxy.example.org/?key=SECRET'", "query or fragment"),
        ("base = 'https://proxy.example.org/#SECRET'", "query or fragment"),
        ("base = 'https://proxy.example.org/v1/chat/completions'", "not a route"),
        ("base = 'https://proxy.example.org/v1'", "not a route"),
        ("base = 'https://proxy.example.org:99999'", "not a valid URL"),
        ("base = 'https://proxy example.org'", "whitespace"),
        ("base = 1", "endpoint.base must be a string"),
        ("base = 'https://p.example.org'\nmodels = 'org/model'", "list of strings"),
        ("base = 'https://p.example.org'\nmodels = ['sk proj SECRET']", r"models\[0\] is not"),
        ("base = 'https://p.example.org'\nmodels = ['org/m', 'org--m']", r"models\[1\] repeats"),
        ("base = 'https://p.example.org'\nstub_models = 'yes'", "stub_models must be"),
        ("models = ['org/model']", "need a proxy"),
        ("api_key = 'SECRET'", "must not hold credentials"),
        ("hf-token = 'SECRET'", "must not hold credentials"),
        ("basse = 'https://p.example.org'", r"unknown key\(s\) in \[endpoint\]"),
    ],
)
def test_invalid_endpoint_fails_without_echoing_the_value(tmp_path, endpoint, message):
    path = write(tmp_path, ASSISTANT + f"[endpoint]\n{endpoint}\n")
    with pytest.raises(learn_site.SiteConfigError, match=message) as caught:
        learn_site.load_site_config(path, environ={})
    assert "SECRET" not in str(caught.value)


def test_too_many_models_are_refused(tmp_path):
    models = ", ".join(f"'org/m{i}'" for i in range(learn_site.MAX_ENDPOINT_MODELS + 1))
    path = write(
        tmp_path, ASSISTANT + f"[endpoint]\nbase = 'https://p.example.org'\nmodels = [{models}]\n"
    )
    with pytest.raises(learn_site.SiteConfigError, match="more than 32 models"):
        learn_site.load_site_config(path, environ={})


def test_credential_check_matches_whole_words_only(tmp_path):
    path = write(tmp_path, MINIMAL.replace("[project]\n", "[project]\nkeywords = 'x'\n"))
    with pytest.raises(learn_site.SiteConfigError, match=r"unknown key\(s\) in \[project\]"):
        learn_site.load_site_config(path, environ={})
    path = write(tmp_path, MINIMAL.replace("[project]\n", "[project]\nopenai_api_key = 'SECRET'\n"))
    with pytest.raises(learn_site.SiteConfigError, match="must not hold credentials"):
        learn_site.load_site_config(path, environ={})


def test_environment_overrides_the_endpoint_base(tmp_path):
    path = write(tmp_path, ASSISTANT + "[endpoint]\nbase = 'https://file.example.org'\n")
    env = {learn_site.ENDPOINT_ENV: " https://env.example.org/ "}
    endpoint = learn_site.load_site_config(path, environ=env).endpoint
    assert (endpoint.base, endpoint.source) == ("https://env.example.org", "AI_PROXY_BASE")
    blank = learn_site.load_site_config(path, environ={learn_site.ENDPOINT_ENV: "  "}).endpoint
    assert blank.base == "https://file.example.org"
    with pytest.raises(learn_site.SiteConfigError, match="environment variable AI_PROXY_BASE"):
        learn_site.load_site_config(path, environ={learn_site.ENDPOINT_ENV: "http://x.example"})


def test_environment_overrides_the_runtime(tmp_path):
    path = write(tmp_path, MINIMAL)
    env = {learn_site.RUNTIME_ENV: " endpoint ", learn_site.ENDPOINT_ENV: "https://env.example.org"}
    site = learn_site.load_site_config(path, environ=env)
    assert (site.runtime, site.endpoint.base) == ("endpoint", "https://env.example.org")
    # Blank means "use site.toml"; an unknown value is refused without guessing.
    assert (
        learn_site.load_site_config(path, environ={learn_site.RUNTIME_ENV: " "}).runtime == "none"
    )
    with pytest.raises(learn_site.SiteConfigError, match="AI_LEARN_RUNTIME must be one of"):
        learn_site.load_site_config(path, environ={learn_site.RUNTIME_ENV: "Endpoint"})
    # The override still needs a proxy, and "none" switches a configured site off.
    with pytest.raises(learn_site.SiteConfigError, match="needs the AI proxy's public URL"):
        learn_site.load_site_config(path, environ={learn_site.RUNTIME_ENV: "endpoint"})
    on = write(
        tmp_path,
        MINIMAL + "[ai_learn]\nruntime = 'endpoint'\n[endpoint]\nbase = 'https://p.example.org'\n",
    )
    assert learn_site.load_site_config(on, environ={}).runtime == "endpoint"
    with pytest.raises(learn_site.SiteConfigError, match="AI_LEARN_RUNTIME"):
        learn_site.load_site_config(on, environ={learn_site.RUNTIME_ENV: "none"})


def test_an_endpoint_with_the_static_runtime_is_refused(tmp_path):
    path = write(tmp_path, MINIMAL)
    env = {learn_site.ENDPOINT_ENV: "https://env.example.org"}
    with pytest.raises(learn_site.SiteConfigError, match=r"from AI_PROXY_BASE.*runtime = 'none'"):
        learn_site.load_site_config(path, environ=env)
    path = write(tmp_path, MINIMAL + "[endpoint]\nbase = 'https://p.example.org'\n")
    with pytest.raises(learn_site.SiteConfigError, match=r"from site\.toml"):
        learn_site.load_site_config(path, environ={})


def test_assistant_settings_without_a_proxy_keep_the_api_off():
    settings = learn_site.assistant_settings(learn_site.Endpoint("", (), True, ""))
    assert settings == {
        "ai_assistant_panel_api_enabled": False,
        "ai_assistant_panel_stub_models": False,
    }


def test_assistant_settings_point_every_model_at_the_proxy(tmp_path):
    path = write(
        tmp_path,
        ASSISTANT
        + "[endpoint]\nbase = 'https://me-proxy.hf.space'\n"
        + "models = ['meta-llama/Llama-3.3-70B-Instruct', 'qwen3:8b']\nstub_models = false\n",
    )
    environ = {"NEBIUS_API_KEY": "SECRET", "HF_TOKEN": "SECRET"}
    settings = learn_site.assistant_settings(
        learn_site.load_site_config(path, environ=environ).endpoint
    )
    chat = "https://me-proxy.hf.space/v1/chat/completions"
    assert settings["ai_assistant_panel_api_url"] == chat
    assert [
        (m["id"], m["model"], m["endpoint"]) for m in settings["ai_assistant_panel_api_models"]
    ] == [
        ("meta-llama--Llama-3.3-70B-Instruct", "meta-llama/Llama-3.3-70B-Instruct", chat),
        ("qwen3:8b", "qwen3:8b", chat),
    ]
    assert settings["ai_assistant_panel_stub_models"] is False
    assert settings["ai_assistant_endpoint_profiles"]["site"]["base"] == "https://me-proxy.hf.space"
    assert all(key.startswith("ai_assistant_") for key in settings)
    assert "SECRET" not in repr(settings)


# ---------------------------------------------------------------------------
# runtime = "endpoint": the Learn studios use the proxy, no assistant panel
# ---------------------------------------------------------------------------

ENDPOINT_RUNTIME = MINIMAL + "[ai_learn]\nruntime = 'endpoint'\n"


def test_the_endpoint_runtime_needs_a_proxy(tmp_path):
    path = write(tmp_path, ENDPOINT_RUNTIME)
    with pytest.raises(
        learn_site.SiteConfigError, match=r"runtime = 'endpoint' needs the AI proxy"
    ):
        learn_site.load_site_config(path, environ={})
    site = learn_site.load_site_config(
        path, environ={learn_site.ENDPOINT_ENV: "https://p.example.org"}
    )
    assert (site.runtime, site.endpoint.base, site.endpoint.source) == (
        "endpoint",
        "https://p.example.org",
        "AI_PROXY_BASE",
    )


def test_the_static_runtime_points_at_both_runtimes_that_use_a_proxy(tmp_path):
    path = write(tmp_path, MINIMAL + "[endpoint]\nbase = 'https://p.example.org'\n")
    with pytest.raises(learn_site.SiteConfigError, match=r"runtime = 'endpoint'.*or\s+'assistant'"):
        learn_site.load_site_config(path, environ={})


def test_learn_endpoint_settings_map_the_table_one_to_one(tmp_path):
    path = write(
        tmp_path,
        ENDPOINT_RUNTIME
        + "[endpoint]\nbase = 'https://me-proxy.hf.space/'\n"
        + "models = ['org/a', 'org/b']\nstub_models = false\n",
    )
    environ = {"NEBIUS_API_KEY": "SECRET"}
    settings = learn_site.learn_endpoint_settings(
        learn_site.load_site_config(path, environ=environ).endpoint
    )
    assert settings == {
        "ai_learn_endpoint": {
            "base": "https://me-proxy.hf.space",
            "models": ["org/a", "org/b"],
            "stub_models": False,
        }
    }


def test_the_endpoint_runtime_needs_a_stack_that_has_it(tmp_path):
    stack = learn_site.resolve_stack(REPO, "vendored")
    learn_site.check_members(stack, media=False, runtime="endpoint")
    old = tmp_path / "_sphinx_ext"
    (old / "_sphinx_ai_learn").mkdir(parents=True)
    older = dataclasses.replace(stack, directory=old)
    with pytest.raises(learn_site.SiteConfigError, match=r"sync --upgrade"):
        learn_site.check_members(older, media=False, runtime="endpoint")
    learn_site.check_members(older, media=False, runtime="none")


def test_documented_backend_urls_are_the_chat_route():
    """
    The proxy posts to ``BACKEND_URL`` as given, so every documented example
    must name the chat route; an API base (``.../v1``) would fail every request.
    """
    docs = [*REPO.joinpath("docs").rglob("*.rst"), REPO / "README.md"]
    found = []
    for path in docs:
        for match in re.finditer(
            r"BACKEND_URL=(\S+?)(?:``|`|\s|$)", path.read_text(encoding="utf-8")
        ):
            found.append((path.name, match.group(1)))
    assert found, "no BACKEND_URL example found"
    for name, url in found:
        assert url.endswith("/chat/completions"), (name, url)
