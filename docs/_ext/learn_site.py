# docs/_ext/learn_site.py
#
# SPDX-License-Identifier: BSD-3-Clause
"""
Site configuration, extension-stack resolution and preflight checks.

This module is the template's only glue code between ``site.toml`` (what the
site owner edits), the scikit-plots Sphinx stack (vendored or installed) and
Sphinx. It is imported by ``docs/conf.py`` and by ``tools/learn_content.py``,
and it is also a tiny Sphinx extension (:func:`setup`).

Importing it needs only the standard library (plus ``tomli`` on Python 3.10);
Sphinx is imported lazily inside the Sphinx-facing functions.

Notes
-----
**User notes.** Edit ``site.toml``, not this file. Four environment variables
override it for one run:

- ``SPHINX_EXT_SOURCE`` -- ``vendored`` (default), ``installed`` or the
  absolute path of a ``_sphinx_ext`` directory (live upstream development);
- ``SPHINX_THEME`` -- one of :data:`THEMES` (used by the CI theme matrix);
- ``AI_PROXY_BASE`` -- the public base URL of the AI proxy (``[endpoint]
  base``), for example set in Read the Docs. It is written into the HTML, so
  it is never a secret; provider keys stay on the proxy;
- ``AI_LEARN_RUNTIME`` -- ``none``, ``endpoint`` or ``assistant``
  (``[ai_learn] runtime``). With ``AI_PROXY_BASE`` it turns the AI on from
  the Read the Docs settings alone.

**Developer notes.** Every check fails closed with a message that names the
file to edit or the command to run. The three stack sources are mutually
exclusive per process: upstream's ``_extension_setup.check_namespace`` refuses a
second root, and :func:`resolve_stack` refuses to switch roots after one was
imported.

Examples
--------
>>> sorted(THEMES)[:2]
['alabaster', 'furo']
>>> parse_stack_source("vendored")
('vendored', None)
"""

from __future__ import annotations

import dataclasses
import hashlib
import importlib
import importlib.util
import json
import os
import platform
import re
import sys
import urllib.parse
from collections.abc import Mapping
from pathlib import Path

__all__ = [
    "ENDPOINT_ENV",
    "REQUIRED_STACK_API",
    "RUNTIME_ENV",
    "STACK_ROOTS",
    "THEMES",
    "Endpoint",
    "SiteConfig",
    "SiteConfigError",
    "Stack",
    "assistant_settings",
    "check_look_further",
    "enabled_profiles",
    "learn_endpoint_settings",
    "load_site_config",
    "parse_stack_source",
    "required_members",
    "resolve_stack",
    "setup",
    "vendored_tree_problems",
]

#: Template version; also written into the build manifest.
TEMPLATE_VERSION = "1.0.0"
#: ``site.toml`` schema this module reads.
SITE_SCHEMA = 1
#: Cross-extension API of the scikit-plots stack this template is written for
#: (``_sphinx_ext.SPHINX_EXT_STACK_API``). Upstream bumps it only for an
#: incompatible change, so a mismatch must stop the build.
REQUIRED_STACK_API = 1
#: Import roots of the stack, by source kind.
STACK_ROOTS = {
    "vendored": "_sphinx_ext",
    "installed": "scikitplot._externals._sphinx_ext",
    "path": "_sphinx_ext",
}
#: Supported themes: name -> (import name, requirement to install).
THEMES = {
    "pydata_sphinx_theme": ("pydata_sphinx_theme", "pydata-sphinx-theme"),
    "furo": ("furo", "furo"),
    "alabaster": ("alabaster", "alabaster (ships with Sphinx)"),
}
#: Members that a configuration needs beyond ``_sphinx_ai_learn`` itself.
#: Mirrors the conditional ``setup_extension`` calls upstream; the vendoring
#: tool fails if upstream adds a conditional dependency this table lacks.
FEATURE_MEMBERS = {
    "media": ("_sphinx_gallery_grid", "_sphinxcontrib_youtube"),
    "assistant": ("_sphinx_ai_assistant",),
}
#: Python packages a profile needs at build time, as ``(distribution, import
#: name)`` pairs. ``requirements/<profile>.txt`` installs exactly these, and a
#: test proves the two lists and ``requirements/constraints-min.txt`` agree.
FEATURE_REQUIREMENTS = {
    # _sphinxcontrib_youtube imports requests, and _sphinx_gallery_grid imports
    # yaml through _sphinx_collection, at import time (DESIGN.md F6).
    "media": (("pyyaml", "yaml"), ("requests", "requests")),
    # _sphinx_ai_assistant writes page.md and llms.txt from the built HTML;
    # without these it warns, so a strict (-W) build fails (DESIGN.md F10).
    "assistant": (("beautifulsoup4", "bs4"), ("markdownify", "markdownify")),
}
#: Environment variable that overrides ``[endpoint] base`` for one build (the
#: name the scikit-plots sites use). Its value ends up in the HTML.
ENDPOINT_ENV = "AI_PROXY_BASE"
#: Environment variable that overrides ``[ai_learn] runtime`` for one build, so
#: a Read the Docs project can switch the AI on with two variables and no edit
#: to ``site.toml`` (whose default stays ``"none"`` for every clone).
RUNTIME_ENV = "AI_LEARN_RUNTIME"
#: Chat route every scikit-plots proxy serves below its base URL.
CHAT_ROUTE = "/v1/chat/completions"
#: Kinds of files a record can name; the extension keeps the same list (a test
#: compares them). Each is a key of ``[media_store]``.
MEDIA_KINDS = ("document", "image", "audio", "video")
#: Most model ids one site lists; every entry is serialised into every page.
MAX_ENDPOINT_MODELS = 32
_ID_RE = re.compile(r"[a-z][a-z0-9_-]{0,63}")
#: ``https://host/owner/name``. The names of the stores follow only from this
#: form: an organization has no name, and a GitLab group in a group has no
#: counterpart on the platform that keeps the films.
_OWNER_AND_NAME_RE = re.compile(r"https://[^/?#]+/[\w.-]+/[\w.-]+/?")
#: Provider model ids as proxies route them (``owner/name``, ``name:tag``).
_MODEL_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,199}")
#: Hosts where plain ``http://`` is acceptable: a proxy on the author's machine.
_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
#: Words that mark a setting name as a credential. Matched against the parts of
#: an unknown key split on ``_``/``-``, so ``api_key`` matches and ``keywords``
#: does not.
_CREDENTIAL_WORDS = frozenset(
    {"key", "apikey", "token", "secret", "password", "credential", "credentials", "bearer"}
)
_SEARCH_VARIANTS = ("pill-overflow", "classic")
#: ``"endpoint"``: the Learn studios talk to one proxy without the assistant
#: panel (needs a stack with ``_sphinx_ai_learn/_endpoint.py``).
_RUNTIMES = ("none", "assistant", "endpoint")


class SiteConfigError(ValueError):
    """``site.toml`` or the environment selects an invalid configuration."""


# ---------------------------------------------------------------------------
# site.toml
# ---------------------------------------------------------------------------


@dataclasses.dataclass(frozen=True)
class SiteConfig:
    """
    Validated contents of ``site.toml``.

    Parameters
    ----------
    path : pathlib.Path
        The file that was read.
    project, author, copyright, language : str
        Sphinx project metadata.
    repository_url : str
        HTTPS URL of the site's repository, or ``""``.
    base_url : str
        Canonical HTTPS base URL, or ``""`` (Read the Docs supplies one).
    theme : str
        One of :data:`THEMES`.
    content_root, site_id, runtime, explorer_search_variant : str
        ``ai_learn_*`` options of the extension.
    media : bool
        ``ai_learn_media``.
    media_store : mapping
        ``ai_learn_media_store``: where the files are kept that records name.
    look_further : mapping
        ``ai_learn_look_further``: the address of each search page by its name.
    stack_source : str
        ``vendored``, ``installed`` or an absolute ``_sphinx_ext`` path.
    manifest : bool
        Write ``build-manifest.json`` into the HTML output.
    endpoint : Endpoint
        Where the pages' AI requests go; public values only.
    """

    path: Path
    project: str
    author: str
    copyright: str
    language: str
    repository_url: str
    base_url: str
    theme: str
    content_root: str
    site_id: str
    runtime: str
    media: bool
    media_store: Mapping[str, object]
    look_further: Mapping[str, object]
    explorer_search_variant: str
    stack_source: str
    manifest: bool
    endpoint: Endpoint


@dataclasses.dataclass(frozen=True)
class Endpoint:
    """
    The AI proxy a site's pages talk to; every value is public.

    Parameters
    ----------
    base : str
        Base URL of the proxy without a trailing slash, or ``""`` for none.
    models : tuple of str
        Provider model ids the proxy routes (its ``ALLOWED_MODELS``).
    stub_models : bool
        Offer the proxy's built-in stub models (no provider call, no key).
    source : str
        Where ``base`` came from: ``"site.toml"``, :data:`ENDPOINT_ENV`, or
        ``""`` when there is no endpoint.

    Notes
    -----
    **User note.** Provider keys (Nebius, OpenAI, Hugging Face) are secrets of
    the proxy deployment, never of the site: anything a docs build reads can be
    written into the published HTML.
    """

    base: str
    models: tuple[str, ...]
    stub_models: bool
    source: str


def _load_toml(path: Path) -> dict:
    """Parse TOML with :mod:`tomllib`, or ``tomli`` on Python 3.10."""
    try:
        import tomllib  # noqa: PLC0415 -- Python >= 3.11
    except ModuleNotFoundError:  # pragma: no cover - Python 3.10 only
        try:
            import tomli as tomllib  # noqa: PLC0415
        except ModuleNotFoundError as exc:
            raise SiteConfigError(
                "Python 3.10 needs 'tomli' to read site.toml: pip install -r requirements/docs.txt"
            ) from exc
    try:
        with path.open("rb") as stream:
            return tomllib.load(stream)
    except FileNotFoundError as exc:
        raise SiteConfigError(f"{path} not found; copy it from the template") from exc
    except tomllib.TOMLDecodeError as exc:
        raise SiteConfigError(f"{path} is not valid TOML: {exc}") from exc


def _table(data: Mapping, name: str, allowed: set[str]) -> Mapping:
    """Return one sub-table, rejecting unknown keys (typos must not be ignored)."""
    table = data.get(name, {})
    if not isinstance(table, dict):
        raise SiteConfigError(f"site.toml: [{name}] must be a table")
    unknown = sorted(set(table) - allowed)
    credentials = [key for key in unknown if _names_a_credential(key)]
    if credentials:
        raise SiteConfigError(
            f"site.toml: [{name}] must not hold credentials ({credentials}): a docs build "
            "can publish anything it reads. Keep provider keys on the AI proxy as server "
            "secrets; see docs/guide/endpoints.rst"
        )
    if unknown:
        raise SiteConfigError(
            f"site.toml: unknown key(s) in [{name}]: {unknown}. Correct the name or remove the "
            "key; CHANGELOG.md names the keys that are gone"
        )
    return table


def _names_a_credential(key: str) -> bool:
    """Return whether a setting name reads as a credential (``api_key``, ``hf_token``)."""
    return any(part in _CREDENTIAL_WORDS for part in re.split(r"[_\-]+", str(key).lower()))


def _text(table: Mapping, key: str, default: str, *, where: str, limit: int = 200) -> str:
    """Return a bounded single-line string option."""
    value = table.get(key, default)
    if not isinstance(value, str):
        raise SiteConfigError(f"site.toml: {where}.{key} must be a string")
    if len(value) > limit or any(ord(ch) < 32 for ch in value):
        raise SiteConfigError(f"site.toml: {where}.{key} is too long or has control characters")
    return value.strip()


def _https_or_empty(value: str, where: str) -> str:
    """Accept ``""`` or an ``https://`` URL without credentials."""
    if not value:
        return ""
    if not re.fullmatch(r"https://[^\s/@:]+(:\d+)?(/[^\s]*)?", value):
        raise SiteConfigError(f"site.toml: {where} must be an https:// URL or empty, got {value!r}")
    return value


def _media_store(table: Mapping, repository_url: str) -> dict[str, object]:
    """
    Return ``ai_learn_media_store``: where the files are kept that records name.

    Parameters
    ----------
    table : mapping
        ``[media_store]``: for each kind of :data:`MEDIA_KINDS` one place or a
        list, the main place first. The extension reads the words.
    repository_url : str
        Repository of the site, or ``""``. The names of the stores follow from
        it: ``lab/course`` keeps its pictures in ``lab/course-image``.

    Returns
    -------
    dict
        Empty when nothing says where files are. A site without stored files
        builds as before; the first record that names one stops the build.

    Raises
    ------
    SiteConfigError
        When a place is not a text.

    Examples
    --------
    >>> _media_store({}, "https://github.com/lab/course")
    {'site': 'https://github.com/lab/course'}
    >>> _media_store({"image": "/_static/media"}, "")
    {'image': ['/_static/media']}
    >>> _media_store({}, "https://gitlab.com/lab/group/course")
    {}
    """
    places: dict[str, object] = {}
    for kind, value in table.items():
        names = [value] if isinstance(value, str) else value
        if not (
            isinstance(names, list)
            and names
            and all(isinstance(name, str) and name.strip() for name in names)
        ):
            raise SiteConfigError(
                f"site.toml: media_store.{kind} must be a place such as "
                '"github" or "/_static/media", or a list of places'
            )
        places[kind] = names
    if repository_url and (places or _OWNER_AND_NAME_RE.fullmatch(repository_url)):
        return {"site": repository_url, **places}
    return places


def _look_further(data: Mapping) -> Mapping[str, object]:
    """Return ``[look_further]``. Its owner chooses the names, so none is unknown."""
    table = data.get("look_further", {})
    if not isinstance(table, dict):
        raise SiteConfigError("site.toml: [look_further] must be a table")
    return table


def _proxy_base(value: str, where: str) -> str:
    """
    Validate and normalise the base URL of an AI proxy.

    Parameters
    ----------
    value : str
        Candidate URL; ``""`` means no endpoint.
    where : str
        Name used in messages (a ``site.toml`` key or :data:`ENDPOINT_ENV`).

    Returns
    -------
    str
        ``scheme://host[:port][/path]`` without a trailing slash, or ``""``.

    Raises
    ------
    SiteConfigError
        For anything but ``https://`` (``http://`` only on loopback hosts),
        credentials, a query or fragment, whitespace, or a ``/v1`` route.
        Messages never repeat the value: a pasted key must not reach CI logs.
    """
    if not value:
        return ""
    if len(value) > 2048 or any(ch.isspace() or ord(ch) < 32 for ch in value):
        raise SiteConfigError(f"{where} is too long or contains whitespace")
    try:
        parts = urllib.parse.urlsplit(value)
        parts.port  # noqa: B018 -- raises ValueError for a malformed port
    except ValueError:
        raise SiteConfigError(f"{where} is not a valid URL") from None
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower()
    if parts.username is not None or parts.password is not None:
        raise SiteConfigError(
            f"{where} must not carry credentials: keep keys on the AI proxy as server secrets"
        )
    if parts.query or parts.fragment:
        raise SiteConfigError(f"{where} must not have a query or fragment")
    if (
        not host
        or scheme not in ("https", "http")
        or (scheme == "http" and host not in _LOOPBACK_HOSTS)
    ):
        raise SiteConfigError(
            f"{where} must be an https:// URL (http:// only for localhost or 127.0.0.1)"
        )
    path = parts.path.rstrip("/")
    if path == "/v1" or "/v1/" in f"{path}/":
        raise SiteConfigError(f"{where} must be the proxy's base URL, not a route: drop '/v1/...'")
    return f"{scheme}://{parts.netloc.lower()}{path}"


def _endpoint(table: Mapping, runtime: str, environ: Mapping[str, str]) -> Endpoint:
    """
    Build the validated :class:`Endpoint` from ``[endpoint]`` and the environment.

    Parameters
    ----------
    table : mapping
        The ``[endpoint]`` table (unknown keys already rejected).
    runtime : str
        The validated ``ai_learn_runtime``.
    environ : mapping
        Environment; a non-empty :data:`ENDPOINT_ENV` overrides ``base``.

    Returns
    -------
    Endpoint

    Raises
    ------
    SiteConfigError
        On an invalid value, models without a base, or a base with
        ``runtime = "none"`` (which sends no requests, so the base would be
        silently unused).
    """
    from_env = str(environ.get(ENDPOINT_ENV, "") or "").strip()
    if from_env:
        base, source = _proxy_base(from_env, f"environment variable {ENDPOINT_ENV}"), ENDPOINT_ENV
    else:
        raw = table.get("base", "")
        if not isinstance(raw, str):
            raise SiteConfigError("site.toml: endpoint.base must be a string")
        base = _proxy_base(raw.strip(), "site.toml: endpoint.base")
        source = "site.toml" if base else ""
    raw_models = table.get("models", [])
    if not isinstance(raw_models, list) or not all(isinstance(m, str) for m in raw_models):
        raise SiteConfigError("site.toml: endpoint.models must be a list of strings")
    if len(raw_models) > MAX_ENDPOINT_MODELS:
        raise SiteConfigError(
            f"site.toml: endpoint.models lists more than {MAX_ENDPOINT_MODELS} models"
        )
    models: list[str] = []
    panel_ids: set[str] = set()
    for index, raw_model in enumerate(raw_models):
        model = raw_model.strip()
        if not _MODEL_RE.fullmatch(model):
            raise SiteConfigError(
                f"site.toml: endpoint.models[{index}] is not a model id "
                "(letters, digits and . _ : / -)"
            )
        if _panel_id(model) in panel_ids:
            raise SiteConfigError(f"site.toml: endpoint.models[{index}] repeats an earlier model")
        panel_ids.add(_panel_id(model))
        models.append(model)
    stub_models = table.get("stub_models", True)
    if not isinstance(stub_models, bool):
        raise SiteConfigError("site.toml: endpoint.stub_models must be true or false")
    if models and not base:
        raise SiteConfigError(
            f"site.toml: endpoint.models need a proxy: set endpoint.base or {ENDPOINT_ENV}"
        )
    if runtime == "endpoint" and not base:
        raise SiteConfigError(
            f"[ai_learn] runtime = 'endpoint' needs the AI proxy's public URL: set "
            f"endpoint.base in site.toml or {ENDPOINT_ENV}"
        )
    if base and runtime == "none":
        raise SiteConfigError(
            f"an AI endpoint is set (from {source}) but [ai_learn] runtime = 'none' sends "
            "no requests: set runtime = 'endpoint' (the studios, no assistant panel) or "
            f"'assistant' (the assistant profile), in site.toml or as {RUNTIME_ENV}, or "
            f"clear endpoint.base and {ENDPOINT_ENV}"
        )
    return Endpoint(base=base, models=tuple(models), stub_models=stub_models, source=source)


def _panel_id(model: str) -> str:
    """Return the assistant's picker id for a model id (``/`` is not allowed there)."""
    return model.replace("/", "--")


def learn_endpoint_settings(endpoint: Endpoint) -> dict[str, object]:
    """
    Return the ``ai_learn_endpoint`` option of the ``endpoint`` runtime.

    Parameters
    ----------
    endpoint : Endpoint
        The validated endpoint of the site; its base is set.

    Returns
    -------
    dict
        ``{"ai_learn_endpoint": {"base", "models", "stub_models"}}`` for
        ``docs/conf.py``. The extension validates it again and publishes it
        to the pages; the Learn studios then use the proxy directly.

    Examples
    --------
    >>> learn_endpoint_settings(
    ...     Endpoint("https://me-proxy.hf.space", ("org/model-a",), True, "site.toml")
    ... )["ai_learn_endpoint"]["models"]
    ['org/model-a']
    """
    return {
        "ai_learn_endpoint": {
            "base": endpoint.base,
            "models": list(endpoint.models),
            "stub_models": endpoint.stub_models,
        }
    }


def assistant_settings(endpoint: Endpoint) -> dict[str, object]:
    """
    Return the ``ai_assistant_*`` options that point the assistant at a proxy.

    Parameters
    ----------
    endpoint : Endpoint
        The validated endpoint of the site.

    Returns
    -------
    dict
        Sphinx options for ``docs/conf.py``. Without a base the panel's API
        mode stays off; with one, every model (and, if enabled, the proxy's
        stub models) targets ``<base>/v1/chat/completions``, and the Learn
        studios derive their media routes from the same base.

    Notes
    -----
    **Developer note.** Only public values appear here; the result is
    serialised into every page. ``provider`` is ``"custom"`` because the
    proxy, not the browser, decides which provider serves a model.

    Examples
    --------
    >>> settings = assistant_settings(
    ...     Endpoint("https://me-proxy.hf.space", ("org/model-a",), True, "site.toml")
    ... )
    >>> settings["ai_assistant_panel_api_url"]
    'https://me-proxy.hf.space/v1/chat/completions'
    >>> settings["ai_assistant_panel_api_models"][0]["id"]
    'org--model-a'
    """
    if not endpoint.base:
        return {"ai_assistant_panel_api_enabled": False, "ai_assistant_panel_stub_models": False}
    chat = endpoint.base + CHAT_ROUTE
    return {
        "ai_assistant_panel_api_enabled": True,
        "ai_assistant_panel_api_url": chat,
        "ai_assistant_panel_api_models": [
            {
                "id": _panel_id(model),
                "provider": "custom",
                "model": model,
                "endpoint": chat,
                "label": model,
            }
            for model in endpoint.models
        ],
        "ai_assistant_panel_stub_models": endpoint.stub_models,
        "ai_assistant_endpoint_profiles": {"site": {"label": "Site proxy", "base": endpoint.base}},
        "ai_assistant_endpoint_default_profile": "site",
    }


def load_site_config(path: Path, environ: Mapping[str, str] | None = None) -> SiteConfig:
    r"""
    Read and validate ``site.toml``, applying environment overrides.

    Parameters
    ----------
    path : pathlib.Path
        Location of ``site.toml``.
    environ : mapping, optional
        Environment used for ``SPHINX_EXT_SOURCE``, ``SPHINX_THEME`` and
        :data:`ENDPOINT_ENV`; defaults to :data:`os.environ`.

    Returns
    -------
    SiteConfig
        Validated, normalised configuration.

    Raises
    ------
    SiteConfigError
        On a missing file, an unknown key, a wrong type or an invalid value.

    Examples
    --------
    >>> import tempfile, pathlib
    >>> tmp = pathlib.Path(tempfile.mkdtemp()) / "site.toml"
    >>> _ = tmp.write_text('schema = 1\n[project]\nname = "Demo"\n', encoding="utf-8")
    >>> load_site_config(tmp, environ={}).site_id
    'learn-hub'
    """
    environ = os.environ if environ is None else environ
    data = _load_toml(path)
    unknown = sorted(
        set(data)
        - {
            "schema",
            "project",
            "theme",
            "ai_learn",
            "media_store",
            "look_further",
            "stack",
            "build",
            "endpoint",
        }
    )
    if unknown:
        raise SiteConfigError(f"site.toml: unknown top-level key(s): {unknown}")
    if data.get("schema") != SITE_SCHEMA:
        raise SiteConfigError(
            f"site.toml: schema must be {SITE_SCHEMA} (got {data.get('schema')!r}); "
            "see CHANGELOG.md for migrations"
        )
    project = _table(
        data, "project", {"name", "author", "copyright", "language", "repository_url", "base_url"}
    )
    theme = _table(data, "theme", {"name"})
    learn = _table(
        data,
        "ai_learn",
        {
            "content_root",
            "site_id",
            "runtime",
            "media",
            "explorer_search_variant",
        },
    )
    media_store = _table(data, "media_store", set(MEDIA_KINDS))
    stack = _table(data, "stack", {"source"})
    build = _table(data, "build", {"manifest"})
    endpoint_table = _table(data, "endpoint", {"base", "models", "stub_models"})

    name = _text(project, "name", "", where="project", limit=100)
    if not name:
        raise SiteConfigError("site.toml: project.name is required")
    author = _text(project, "author", f"{name} contributors", where="project")
    theme_name = environ.get("SPHINX_THEME") or _text(
        theme, "name", "pydata_sphinx_theme", where="theme"
    )
    if theme_name not in THEMES:
        raise SiteConfigError(
            f"theme {theme_name!r} is not supported; choose one of {sorted(THEMES)}"
        )
    content_root = _text(learn, "content_root", "learn-ai", where="ai_learn")
    if not all(_ID_RE.fullmatch(part) for part in content_root.split("/")):
        raise SiteConfigError("site.toml: ai_learn.content_root must be lowercase/slug segments")
    site_id = _text(learn, "site_id", "learn-hub", where="ai_learn", limit=64)
    if not _ID_RE.fullmatch(site_id):
        raise SiteConfigError("site.toml: ai_learn.site_id must match [a-z][a-z0-9_-]*")
    runtime = _text(learn, "runtime", "none", where="ai_learn")
    if runtime not in _RUNTIMES:
        raise SiteConfigError(f"site.toml: ai_learn.runtime must be one of {_RUNTIMES}")
    env_runtime = str(environ.get(RUNTIME_ENV, "") or "").strip()
    if env_runtime:
        if env_runtime not in _RUNTIMES:
            raise SiteConfigError(f"{RUNTIME_ENV} must be one of {_RUNTIMES}")
        runtime = env_runtime
    media = learn.get("media", False)
    if not isinstance(media, bool):
        raise SiteConfigError("site.toml: ai_learn.media must be true or false")
    variant = _text(learn, "explorer_search_variant", "pill-overflow", where="ai_learn")
    if variant not in _SEARCH_VARIANTS:
        raise SiteConfigError(
            f"site.toml: ai_learn.explorer_search_variant must be one of {_SEARCH_VARIANTS}"
        )
    manifest = build.get("manifest", True)
    if not isinstance(manifest, bool):
        raise SiteConfigError("site.toml: build.manifest must be true or false")
    source = environ.get("SPHINX_EXT_SOURCE") or _text(
        stack, "source", "vendored", where="stack", limit=4096
    )
    parse_stack_source(source)  # validates
    repository_url = _https_or_empty(
        _text(project, "repository_url", "", where="project", limit=2048),
        "project.repository_url",
    )
    return SiteConfig(
        path=path,
        project=name,
        author=author,
        copyright=_text(project, "copyright", author, where="project"),
        language=_text(project, "language", "en", where="project", limit=16),
        repository_url=repository_url,
        base_url=_https_or_empty(
            _text(project, "base_url", "", where="project", limit=2048), "project.base_url"
        ),
        theme=theme_name,
        content_root=content_root,
        site_id=site_id,
        runtime=runtime,
        media=media,
        media_store=_media_store(media_store, repository_url),
        look_further=_look_further(data),
        explorer_search_variant=variant,
        stack_source=source,
        manifest=manifest,
        endpoint=_endpoint(endpoint_table, runtime, environ),
    )


# ---------------------------------------------------------------------------
# Extension stack
# ---------------------------------------------------------------------------


@dataclasses.dataclass(frozen=True)
class Stack:
    """
    The scikit-plots extension stack selected for this process.

    Parameters
    ----------
    source : {"vendored", "installed", "path"}
        Where the code comes from.
    root : str
        Import root (``"_sphinx_ext"`` or ``"scikitplot._externals._sphinx_ext"``).
    directory : pathlib.Path
        Directory of the imported root package.
    api : int
        Value of ``SPHINX_EXT_STACK_API`` reported by the stack.
    """

    source: str
    root: str
    directory: Path
    api: int

    def module(self, member: str) -> str:
        """
        Return the dotted module name of a stack member.

        Parameters
        ----------
        member : str
            Member name, e.g. ``"_sphinx_ai_learn"``.

        Returns
        -------
        str
            ``f"{root}.{member}"``.
        """
        return f"{self.root}.{member}"

    def has(self, member: str) -> bool:
        """
        Return whether a member is present, without importing it.

        Parameters
        ----------
        member : str
            Member name.

        Returns
        -------
        bool
            ``True`` when the member package or module exists in this stack.
        """
        return (self.directory / member / "__init__.py").is_file() or (
            self.directory / f"{member}.py"
        ).is_file()


def parse_stack_source(value: str) -> tuple[str, Path | None]:
    """
    Parse a stack source setting.

    Parameters
    ----------
    value : str
        ``"vendored"``, ``"installed"``, or an absolute path of a
        ``_sphinx_ext`` directory.

    Returns
    -------
    tuple of (str, pathlib.Path or None)
        The kind and, for ``"path"``, the directory.

    Raises
    ------
    SiteConfigError
        For any other value, a relative path or a path that is not a
        ``_sphinx_ext`` package.

    Examples
    --------
    >>> parse_stack_source("installed")
    ('installed', None)
    """
    if value in ("vendored", "installed"):
        return value, None
    path = Path(value).expanduser()
    if not path.is_absolute():
        raise SiteConfigError(
            f"stack source must be 'vendored', 'installed' or an absolute path, got {value!r}"
        )
    if path.name != "_sphinx_ext" or not (path / "__init__.py").is_file():
        raise SiteConfigError(f"{path} is not a _sphinx_ext package directory")
    return "path", path.resolve()


def resolve_stack(repo_root: Path, source: str) -> Stack:
    """
    Make the selected stack importable and verify its compatibility.

    Parameters
    ----------
    repo_root : pathlib.Path
        Repository root (``vendor/`` lives there).
    source : str
        Stack source as accepted by :func:`parse_stack_source`.

    Returns
    -------
    Stack
        The imported, API-checked stack.

    Raises
    ------
    SiteConfigError
        If the stack is missing, already imported from another location, or
        reports an incompatible ``SPHINX_EXT_STACK_API``.

    Notes
    -----
    For ``vendored`` and ``path`` the parent directory of ``_sphinx_ext`` is
    prepended to :data:`sys.path` once. If a ``_sphinx_ext`` package is already
    imported from another directory (for example a docs helper package with the
    same name), the call fails instead of mixing two copies in one process.
    """
    kind, path = parse_stack_source(source)
    root = STACK_ROOTS[kind]
    if kind == "vendored":
        path = (repo_root / "vendor" / "_sphinx_ext").resolve()
        if not (path / "__init__.py").is_file():
            raise SiteConfigError(
                f"vendored stack missing at {path}; run: python tools/sphinx_ext_vendor.py sync"
            )
    if path is not None:
        parent = str(path.parent)
        loaded = sys.modules.get("_sphinx_ext")
        if loaded is not None and Path(loaded.__file__).resolve().parent != path:
            raise SiteConfigError(
                f"_sphinx_ext is already imported from {Path(loaded.__file__).parent}; "
                f"refusing to also load {path} in the same process"
            )
        if parent not in sys.path:
            sys.path.insert(0, parent)
    try:
        package = importlib.import_module(root)
    except ImportError as exc:
        hint = (
            "pip install scikit-plots-skinny scikit-plots-sphinx-ext (see README: 'installed' mode)"
            if kind == "installed"
            else "python tools/sphinx_ext_vendor.py check"
        )
        raise SiteConfigError(
            f"cannot import the {kind} extension stack {root!r}: {exc}; {hint}"
        ) from exc
    api = getattr(package, "SPHINX_EXT_STACK_API", None)
    if api != REQUIRED_STACK_API:
        raise SiteConfigError(
            f"{root} reports SPHINX_EXT_STACK_API={api!r}, this template needs "
            f"{REQUIRED_STACK_API}; update the template or pin an older stack"
        )
    stack = Stack(kind, root, Path(package.__file__).resolve().parent, api)
    if not stack.has("_sphinx_ai_learn"):
        raise SiteConfigError(f"{stack.directory} has no _sphinx_ai_learn member")
    return stack


def required_members(*, media: bool, runtime: str) -> tuple[str, ...]:
    """
    Return the stack members a configuration needs besides ``_sphinx_ai_learn``.

    Parameters
    ----------
    media : bool
        ``ai_learn_media``.
    runtime : str
        ``ai_learn_runtime``.

    Returns
    -------
    tuple of str
        Sorted member names.

    Examples
    --------
    >>> required_members(media=True, runtime="none")
    ('_sphinx_gallery_grid', '_sphinxcontrib_youtube')
    """
    members: set[str] = set()
    for profile in enabled_profiles(media=media, runtime=runtime):
        members.update(FEATURE_MEMBERS[profile])
    return tuple(sorted(members))


def enabled_profiles(*, media: bool, runtime: str) -> tuple[str, ...]:
    """
    Return the optional profiles a configuration turns on.

    Parameters
    ----------
    media : bool
        ``ai_learn_media``.
    runtime : str
        ``ai_learn_runtime``.

    Returns
    -------
    tuple of str
        Keys of :data:`FEATURE_MEMBERS` and :data:`FEATURE_REQUIREMENTS`, in a
        fixed order.

    Examples
    --------
    >>> enabled_profiles(media=True, runtime="assistant")
    ('media', 'assistant')
    """
    profiles = []
    if media:
        profiles.append("media")
    if runtime == "assistant":
        profiles.append("assistant")
    return tuple(profiles)


def check_members(stack: Stack, *, media: bool, runtime: str) -> None:
    """
    Fail with instructions when a configuration needs absent stack members.

    Parameters
    ----------
    stack : Stack
        The resolved stack.
    media : bool
        ``ai_learn_media``.
    runtime : str
        ``ai_learn_runtime``.

    Raises
    ------
    SiteConfigError
        Naming the missing members and how to obtain them for this source.
    """
    if (
        runtime == "endpoint"
        and not (stack.directory / "_sphinx_ai_learn" / "_endpoint.py").is_file()
    ):
        raise SiteConfigError(
            f"[ai_learn] runtime = 'endpoint' needs a {stack.source} stack with the endpoint "
            "runtime (_sphinx_ai_learn/_endpoint.py): run python tools/sphinx_ext_vendor.py "
            "sync --upgrade, or set runtime = 'assistant'"
        )
    missing = [m for m in required_members(media=media, runtime=runtime) if not stack.has(m)]
    if not missing:
        return
    if stack.source == "vendored":
        how = (
            "move them from `exclude-conditional` to `optional` in [tool.sphinx-ext-vendor] "
            "of pyproject.toml, then run: python tools/sphinx_ext_vendor.py sync"
        )
    elif stack.source == "installed":
        how = "install the matching extras of scikit-plots-sphinx-ext"
    else:
        how = f"use a complete _sphinx_ext checkout instead of {stack.directory}"
    raise SiteConfigError(
        f"this configuration (media={media}, runtime={runtime!r}) needs {missing}, "
        f"which the {stack.source} stack does not contain: {how}"
    )


def check_look_further(stack: Stack, searches: Mapping[str, object]) -> None:
    """
    Fail with instructions when a search page of ``[look_further]`` cannot be used.

    Parameters
    ----------
    stack : Stack
        The resolved stack.
    searches : mapping
        The address of each search page by its name.

    Raises
    ------
    SiteConfigError
        Naming the entry and what to change, or how to obtain a stack that has
        the setting. An older one would ignore it, and the links would be
        missing without a word.

    Notes
    -----
    **Developer note.** The rules are those of the extension: it is asked here
    only so that the message names ``site.toml``, the file the owner edits.
    """
    if not searches:
        return
    if not (stack.directory / "_sphinx_ai_learn" / "_searches.py").is_file():
        raise SiteConfigError(
            f"site.toml: [look_further] is newer than the {stack.source} stack "
            "(no _sphinx_ai_learn/_searches.py): run python tools/sphinx_ext_vendor.py sync "
            "--upgrade, or empty the table"
        )
    rules = importlib.import_module(stack.module("_sphinx_ai_learn") + "._searches")
    try:
        rules.check_searches(dict(searches))
    except ValueError as exc:
        raise SiteConfigError(f"site.toml: [look_further] {exc}") from exc


def check_theme(theme: str) -> None:
    """
    Fail with an install hint when the configured theme is not importable.

    Parameters
    ----------
    theme : str
        A key of :data:`THEMES`.

    Raises
    ------
    SiteConfigError
        If the theme's package cannot be found.
    """
    module, requirement = THEMES[theme]
    if importlib.util.find_spec(module) is None:
        raise SiteConfigError(f"theme {theme!r} is not installed: pip install {requirement}")


def check_requirements(*, media: bool, runtime: str, find_spec=None) -> None:
    """
    Fail with an install hint when an enabled profile's packages are missing.

    Parameters
    ----------
    media : bool
        ``ai_learn_media``.
    runtime : str
        ``ai_learn_runtime``.
    find_spec : callable, optional
        Lookup used for each import name; defaults to
        :func:`importlib.util.find_spec`. Tests pass a stub.

    Raises
    ------
    SiteConfigError
        Naming the missing distributions and the requirements file of the
        first profile that lacks one.

    Notes
    -----
    **User note.** Each profile has a requirements file:
    ``pip install -r requirements/<profile>.txt``.

    **Developer note.** The lookup uses ``find_spec``, so no package is
    imported here; the check costs a directory scan per package and runs once
    per build, before any extension loads.
    """
    find_spec = importlib.util.find_spec if find_spec is None else find_spec
    for profile in enabled_profiles(media=media, runtime=runtime):
        missing = [
            distribution
            for distribution, module in FEATURE_REQUIREMENTS[profile]
            if find_spec(module) is None
        ]
        if missing:
            raise SiteConfigError(
                f"the {profile} profile needs {missing}, which are not installed: "
                f"pip install -r requirements/{profile}.txt"
            )


# ---------------------------------------------------------------------------
# Vendored-tree integrity (cheap; full check: tools/sphinx_ext_vendor.py check)
# ---------------------------------------------------------------------------


def vendored_tree_problems(repo_root: Path, lock_name: str = "sphinx-ext.lock.json") -> list[str]:
    """
    Compare ``vendor/_sphinx_ext`` with the lock, byte for byte.

    Parameters
    ----------
    repo_root : pathlib.Path
        Repository root.
    lock_name : str, default="sphinx-ext.lock.json"
        Lock file name at the repository root.

    Returns
    -------
    list of str
        Problems (``missing:``, ``modified:``, ``unowned:``); empty when the
        tree matches. Byte-code caches are ignored.
    """
    lock_path = repo_root / lock_name
    dest = repo_root / "vendor" / "_sphinx_ext"
    try:
        lock = json.loads(lock_path.read_text(encoding="utf-8"))
        expected: dict[str, str] = lock["files"]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return [f"lock: cannot read {lock_path.name}: {exc}"]
    problems = []
    present = {}
    for current, dirnames, filenames in os.walk(dest):
        dirnames[:] = [d for d in dirnames if d != "__pycache__"]
        for name in filenames:
            if name.endswith((".pyc", ".pyo")):
                continue
            full = Path(current) / name
            present[full.relative_to(dest).as_posix()] = full
    for rel in sorted(set(expected) - set(present)):
        problems.append(f"missing: {rel}")
    for rel in sorted(set(present) - set(expected)):
        problems.append(f"unowned: {rel}")
    for rel in sorted(set(expected) & set(present)):
        digest = "sha256:" + hashlib.sha256(present[rel].read_bytes()).hexdigest()
        if digest != expected[rel]:
            problems.append(f"modified: {rel}")
    return problems


# ---------------------------------------------------------------------------
# Sphinx extension
# ---------------------------------------------------------------------------


def _check_media_content(app, config) -> None:
    """
    Reject video records with YouTube media when ``ai_learn_media`` is off.

    Runs after the materializer (priority 600), reusing its validated catalog,
    so it costs nothing extra. Without it, each such record fails later with a
    bare ``Unknown directive type "youtube"`` error.
    """
    from sphinx.errors import ConfigError  # noqa: PLC0415

    if getattr(config, "ai_learn_media", False):
        return
    catalog = getattr(app, "_ai_learn_catalog", None)
    if not isinstance(catalog, dict):
        return  # upstream changed its private state; the build still fails loudly later
    offenders = sorted(
        subject["id"]
        for subject in catalog.get("subjects", ())
        if subject.get("kind") == "video" and (subject.get("media") or {}).get("youtube_id")
    )
    if offenders:
        raise ConfigError(
            f"{len(offenders)} video record(s) embed YouTube media but ai_learn_media is false "
            f"({', '.join(offenders[:5])}{', ...' if len(offenders) > 5 else ''}). "
            "Set [ai_learn] media = true in site.toml and vendor the media members "
            "(see README: 'Profiles'), or remove the media.youtube_id fields."
        )


def _check_vendored_tree(app, config) -> None:
    """Warn (an error under ``-W``) when vendored files differ from the lock."""
    from sphinx.util import logging  # noqa: PLC0415

    if config.learn_site_stack_source != "vendored" or not config.learn_site_repo_root:
        return
    problems = vendored_tree_problems(Path(config.learn_site_repo_root))
    if problems:
        logging.getLogger(__name__).warning(
            "vendored _sphinx_ext differs from sphinx-ext.lock.json (%d problem(s), first: %s); "
            "never edit vendor/ by hand -- run `python tools/sphinx_ext_vendor.py sync`, or set "
            "SPHINX_EXT_SOURCE to a checkout to develop upstream code",
            len(problems),
            problems[0],
            type="learn_site",
            subtype="vendored_tree",
        )


def _distribution_version(name: str) -> str | None:
    """Return an installed distribution's version, or ``None``."""
    from importlib import metadata  # noqa: PLC0415

    try:
        return metadata.version(name)
    except metadata.PackageNotFoundError:
        return None


def build_manifest(app) -> dict[str, object]:
    """
    Describe what produced a build, for audits and bug reports.

    Parameters
    ----------
    app : sphinx.application.Sphinx
        The finished application.

    Returns
    -------
    dict
        Template, stack, lock, content revision, theme, extensions and tool
        versions. Contains no paths, environment variables or secrets.
    """
    lock = {}
    if app.config.learn_site_stack_source == "vendored" and app.config.learn_site_repo_root:
        try:
            lock_path = Path(app.config.learn_site_repo_root) / "sphinx-ext.lock.json"
            lock = json.loads(lock_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            lock = {}
    catalog = getattr(app, "_ai_learn_catalog", None) or {}
    return {
        "schema": "learn-site.build-manifest.v1",
        "template_version": TEMPLATE_VERSION,
        "stack": {
            "source": app.config.learn_site_stack_source,
            "locked_commit": (lock.get("source") or {}).get("commit"),
            "locked_tree_digest": lock.get("tree_digest"),
        },
        "content_revision": catalog.get("revision"),
        "builder": app.builder.name,
        "theme": app.config.html_theme,
        # Third-party and local extensions; Sphinx's built-in modules are noise.
        "extensions": sorted(name for name in app.extensions if not name.startswith("sphinx.")),
        "python": platform.python_version(),
        "versions": {
            name: _distribution_version(name)
            for name in (
                "sphinx",
                "docutils",
                "sphinx-design",
                "pydata-sphinx-theme",
                "furo",
                "jinja2",
            )
        },
    }


def _write_manifest(app, exception) -> None:
    """Write ``build-manifest.json`` into HTML output after a successful build."""
    if exception is not None or app.builder.format != "html" or not app.config.learn_site_manifest:
        return
    target = Path(app.outdir) / "build-manifest.json"
    data = json.dumps(build_manifest(app), indent=2, sort_keys=True) + "\n"
    target.write_text(data, encoding="utf-8")


def setup(app) -> dict[str, object]:
    """
    Register the template's preflight checks and build manifest.

    Parameters
    ----------
    app : sphinx.application.Sphinx
        The application.

    Returns
    -------
    dict
        Extension metadata; the extension keeps no environment state.
    """
    app.add_config_value("learn_site_manifest", True, "html", types=[bool])
    # Set by docs/conf.py from the resolved Stack; no rebuild when they change.
    app.add_config_value("learn_site_stack_source", "vendored", "", types=[str])
    app.add_config_value("learn_site_repo_root", "", "", types=[str])
    app.connect("config-inited", _check_vendored_tree, priority=400)
    app.connect("config-inited", _check_media_content, priority=600)
    app.connect("build-finished", _write_manifest)
    return {"version": TEMPLATE_VERSION, "parallel_read_safe": True, "parallel_write_safe": True}
