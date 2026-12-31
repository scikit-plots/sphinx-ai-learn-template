Troubleshooting
===============

Every message below comes from a check that stops the build early with the fix
in the message itself.

.. list-table::
   :header-rows: 1
   :widths: 40 60

   * - Message contains
     - Fix
   * - ``unknown key(s) in [ai_learn]``
     - Typo in ``site.toml``; the message names the table.
   * - ``theme '...' is not installed``
     - ``pip install -r requirements/themes.txt`` or choose another theme.
   * - ``needs ['_sphinx_gallery_grid', ...]``
     - You enabled media or the assistant without vendoring its members; see
       :doc:`customizing` (Profiles).
   * - ``embed YouTube media but ai_learn_media is false``
     - Turn on the media profile, or remove ``media.youtube_id`` from the
       listed video records.
   * - ``ai_learn_media_store does not say where these files are kept``
     - A record names a stored file. Set ``repository_url`` in ``site.toml``, or
       name a place in ``[media_store]``; see :doc:`authoring`.
   * - ``[look_further] '...': the address needs {title} once``
     - Search on that page for one word, copy the address, and put ``{title}``
       where the word stands; see :doc:`customizing`.
   * - ``vendored _sphinx_ext differs from sphinx-ext.lock.json``
     - Someone edited ``vendor/``. Run ``python tools/sphinx_ext_vendor.py sync``
       (add ``--prune-unowned`` for extra files). To change extension code, use a
       checkout with ``SPHINX_EXT_SOURCE``.
   * - ``GitHub Actions is not permitted to create or approve pull requests``
       (in the **Vendor upstream** run)
     - Enable Settings > Actions > General > "Allow GitHub Actions to create and
       approve pull requests"; the workflow already tested the candidate.
   * - ``ref must be a branch, tag or commit name`` (**Vendor upstream**)
     - Give a scikit-plots branch, tag or commit id, or leave ``ref`` empty to
       follow ``[tool.sphinx-ext-vendor].ref``.
   * - The **Vendor upstream** pull request shows no checks
     - A pull request opened with ``GITHUB_TOKEN`` starts no other workflow (a
       GitHub rule); the run already ran the tests and the strict build. Close and
       reopen the pull request to run CI on it.
   * - The commits you added to the **Vendor upstream** pull request are gone
     - The next run replaces its branch. Change extension code upstream; for a
       change of your own, use another branch.
   * - **Publish** in a studio says the publication was queued, but no draft
       pull request appears
     - Open Actions > **AI Learn reviewed publication**. ``GitHub Actions is not
       permitted to create or approve pull requests``: enable that setting (as
       for Vendor upstream). No run at all: the proxy's site profile does not
       name this repository, or its credential lacks Actions read/write here
       (**Run workflow** with operation ``test`` checks the connection).
   * - ``a review of this exact request was closed without merging``
     - Expected: closing a draft discards that request for good. Regenerate or
       edit the draft in the studio; a changed request gets a new ID and branch.
   * - ``the patch must change only docs/.../*.json`` or ``changed files outside``
     - The publication touched something other than canonical JSON, so nothing
       was pushed. Report it with the run link; it is a planner defect, not
       content to fix by hand.
   * - ``undeclared conditional dependencies``
     - Upstream added an optional member. Add it to ``optional`` or
       ``exclude-conditional`` in ``pyproject.toml``.
   * - ``SPHINX_EXT_STACK_API=... this template needs 1``
     - Upstream made an incompatible change; update the template or pin
       ``ref`` to the previous commit.
   * - ``publication.base_revision``
     - The publication file was prepared against an older tree. Regenerate it
       from the current content.
   * - ``the media profile needs [...]`` or ``the assistant profile needs [...]``
     - Install that profile's packages: ``pip install -r requirements/media.txt``
       or ``pip install -r requirements/assistant.txt``.
