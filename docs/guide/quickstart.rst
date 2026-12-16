Quickstart
==========

You need Python 3.10 or newer and git. You do **not** need scikit-plots: the
extension code it ships is vendored in ``vendor/_sphinx_ext`` and verified
against ``sphinx-ext.lock.json``.

Build the site
--------------

.. code-block:: bash

   git clone https://github.com/OWNER/REPO my-site && cd my-site
   python -m venv .venv && . .venv/bin/activate      # Windows: .venv\Scripts\activate
   pip install -r requirements/docs.txt
   python -m sphinx -b html -W --keep-going docs docs/_build/html

Open ``docs/_build/html/index.html``. The same strict build runs in CI and on
Read the Docs, so "works on my machine" means "works when published".

Shortcuts
---------

.. list-table::
   :widths: 35 65

   * - ``make install``
     - create ``.venv`` with ``requirements/dev.txt``
   * - ``make html``
     - the strict build above
   * - ``make live``
     - http://127.0.0.1:8000, rebuilds on save
   * - ``make test``
     - the test suite
   * - ``make check``
     - everything CI checks
   * - ``nox -s docs``
     - same build in an isolated environment (any OS)
   * - ``docker build -t site .``
     - container build; see the ``Dockerfile`` header

What happens during a build
---------------------------

1. ``docs/conf.py`` reads ``site.toml`` and resolves the extension stack
   (vendored by default).
2. At ``config-inited`` the extension loads every canonical JSON file under
   ``docs/learn-ai``, validates it and writes the derived RST next to it, but
   only the files whose bytes changed.
3. Sphinx builds HTML as usual and the template writes
   ``build-manifest.json`` (versions, locked commit, content revision).

The RST under ``docs/learn-ai`` is generated and git-ignored. Edit JSON (or use
the content tool), never that RST.
