Customizing and upgrading
=========================

``site.toml`` is the one file to edit
-------------------------------------

Project name, author, theme, content root, site ID, runtime and media all
live in ``site.toml``. Unknown keys and wrong types stop the build with a
message naming the key, so a typo is never silently ignored. Three environment
variables override it for one run: ``SPHINX_THEME``, ``SPHINX_EXT_SOURCE`` and
``AI_PROXY_BASE`` (the AI proxy's public URL, see :doc:`endpoints`).

Profiles: from a static catalogue to the full studio
----------------------------------------------------

.. list-table::
   :header-rows: 1
   :widths: 15 45 40

   * - Profile
     - ``[tool.sphinx-ext-vendor]`` change
     - ``site.toml`` and requirements
   * - minimal
     - none (default): 5 units, about 1 MB
     - ``runtime = "none"``, ``media = false``
   * - media
     - move ``_sphinx_gallery_grid`` and ``_sphinxcontrib_youtube`` to ``optional``
     - ``media = true``; ``pip install -r requirements/media.txt``
   * - assistant
     - move ``_sphinx_ai_assistant`` to ``optional`` (about 13 MB)
     - ``runtime = "assistant"``; ``pip install -r requirements/assistant.txt``

The AI studios alone need no profile: ``runtime = "endpoint"`` with
``[endpoint]`` (see :doc:`endpoints`).

After editing ``pyproject.toml`` run ``python tools/sphinx_ext_vendor.py sync``.
The tool computes the dependency closure itself (the media profile also brings
``_sphinx_youtube_core``) and refuses to run while any conditional dependency
upstream is undeclared.

Where the extension code comes from
-----------------------------------

.. list-table::
   :widths: 40 60

   * - ``source = "vendored"``
     - ``vendor/_sphinx_ext``, hash-locked (default)
   * - ``source = "installed"``
     - ``pip install scikit-plots-skinny scikit-plots-sphinx-ext`` plus ``requirements/docs.txt``
   * - ``SPHINX_EXT_SOURCE=/abs/...``
     - a live ``scikitplot/_externals/_sphinx_ext`` checkout, for developing the extension itself

One process uses one stack. Never edit ``vendor/`` by hand: the strict build
and CI fail on any byte that differs from the lock.

Overriding the look without forking
-----------------------------------

Project templates come before the extension's, so a file in ``docs/_templates``
with the same name as one of the extension's templates replaces it. Add CSS to
``docs/_static/custom.css``; it loads after the theme and the extension. Prefer
theme CSS variables over the extension's class names.

Upgrading
---------

* **Extension code:** ``python tools/sphinx_ext_vendor.py sync --upgrade``
  re-resolves ``ref`` (default ``main``) and re-vendors. The weekly
  *Vendor upstream* workflow does this, runs the tests and opens one pull
  request for review, or renews the open one.
* **Template improvements:** sites created with ``copier copy`` run
  ``copier update``; sites created with "Use this template" can merge the
  template repository as a second git remote. Your changes stay in ``site.toml``,
  ``docs/learn-ai``, ``docs/_templates`` and ``docs/_static``, so updates rarely
  conflict.
