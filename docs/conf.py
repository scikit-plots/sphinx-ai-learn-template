# docs/conf.py
#
# SPDX-License-Identifier: BSD-3-Clause
"""
Sphinx configuration for an AI Learn site.

Read this file top to bottom: every value comes from ``site.toml`` (edit that
file, not this one) or is a documented, deliberate default. The heavy lifting
lives in ``docs/_ext/learn_site.py``.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from sphinx.errors import ConfigError

DOCS = Path(__file__).resolve().parent
REPO = DOCS.parent
sys.path.insert(0, str(DOCS / "_ext"))

import learn_site

try:
    SITE = learn_site.load_site_config(REPO / "site.toml")
    STACK = learn_site.resolve_stack(REPO, SITE.stack_source)
    learn_site.check_members(STACK, media=SITE.media, runtime=SITE.runtime)
    learn_site.check_look_further(STACK, SITE.look_further)
    learn_site.check_requirements(media=SITE.media, runtime=SITE.runtime)
    learn_site.check_theme(SITE.theme)
except learn_site.SiteConfigError as exc:  # one clean line instead of a traceback
    raise ConfigError(str(exc)) from exc

# -- Project ------------------------------------------------------------------
project = SITE.project
author = SITE.author
copyright = SITE.copyright
language = SITE.language
root_doc = "index"

# -- Extensions ---------------------------------------------------------------
# The AI Learn extension pulls in its own dependencies (sphinx_design, and the
# media/assistant members when enabled); list only what the site uses directly.
extensions = [
    STACK.module("_sphinx_ai_learn"),
    "learn_site",  # preflight checks + build manifest (after the extension)
]

# -- AI Learn -----------------------------------------------------------------
ai_learn_content_root = SITE.content_root
ai_learn_site_id = SITE.site_id
ai_learn_runtime = SITE.runtime
ai_learn_media = SITE.media
ai_learn_media_store = SITE.media_store
ai_learn_look_further = dict(SITE.look_further)
learn_site_stack_source = STACK.source
learn_site_repo_root = str(REPO)
learn_site_manifest = SITE.manifest

# -- AI endpoint --------------------------------------------------------------
# Only public values: the base URL of the AI proxy and model ids. Provider keys
# are secrets of the proxy deployment and never pass through this build
# (docs/guide/endpoints.rst). Nothing here applies while runtime = "none".
# "endpoint": the Learn studios use the proxy directly, no assistant panel.
if SITE.runtime == "assistant":
    globals().update(learn_site.assistant_settings(SITE.endpoint))
elif SITE.runtime == "endpoint":
    globals().update(learn_site.learn_endpoint_settings(SITE.endpoint))

# -- Sources ------------------------------------------------------------------
exclude_patterns = ["_build", "Thumbs.db", ".DS_Store", "**/README.md"]
templates_path = ["_templates"]  # project overrides win over the extension's
# Upstream materializes Sphinx-Design cards with the legacy "^^^" header
# separator, which sphinx-design >= 0.8 deprecates. Suppress exactly that
# subtype until upstream emits `card-header` (see DESIGN.md, finding F3).
suppress_warnings = ["design.card_legacy"]

# -- HTML ---------------------------------------------------------------------
html_theme = SITE.theme
html_title = SITE.project
html_static_path = ["_static"]
html_css_files = ["custom.css"]
html_baseurl = SITE.base_url or os.environ.get("READTHEDOCS_CANONICAL_URL", "")
html_copy_source = False  # generated RST is not an authoring source
html_show_sourcelink = False

if SITE.theme == "pydata_sphinx_theme":
    # Only options that exist across the supported theme range (see
    # requirements/constraints-min.txt); an unknown option is a -W failure.
    html_theme_options = {"navigation_depth": 2, "show_toc_level": 1}
    if SITE.repository_url:
        html_theme_options["github_url"] = SITE.repository_url
