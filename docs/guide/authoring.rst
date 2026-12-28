Authoring content
=================

Canonical JSON under ``docs/learn-ai`` is the only authoring source. Every
change goes through the extension's own publication pipeline, either from the
command line (below) or from the in-browser studio when the assistant runtime
is enabled. Both produce the same reviewed JSON diff.

Content model
-------------

=================  ===========================================================
Kind               Purpose
=================  ===========================================================
Topic              One concept, explained in sections that cite sources
Source             A citable reference with URL, version and exact locators
Open Problem       A scoped question worth investigating
Topic Prompt       A reusable way to study a topic (13 shipped)
Skill              A reusable procedure, e.g. checking a reference (5 shipped)
=================  ===========================================================

Records live in ``<kind-folder>/<created-at>-<digest>/``. The route depends only
on the record's creation time and identity, so a record keeps its URL forever.

Commands
--------

.. code-block:: bash

   python tools/learn_content.py validate                # whole tree, with counts
   python tools/learn_content.py new topic --title "Cross-validation" \
       --summary "Estimate generalization on held-out folds." --domain machine-learning
   python tools/learn_content.py new source --title "scikit-learn: Cross-validation" \
       --url https://scikit-learn.org/1.9/modules/cross_validation.html --metadata-reviewed
   python tools/learn_content.py cite --record topic-cross-validation --section summary \
       --source source-scikit-learn-cross-validation --locator "3.1. Cross-validation"
   python tools/learn_content.py apply reviewed-publication.json   # browser hand-off or v2 file
   python tools/learn_content.py materialize --check     # determinism proof in a clean copy

Rules the tools enforce:

* ``new`` is idempotent by record ID: repeating it changes nothing, and a
  different record under the same ID is refused.
* Sources pass a human metadata gate: ``--metadata-reviewed`` confirms you
  checked the URL, publisher and version.
* ``apply`` is bound to the tree revision it was prepared against. A stale
  file is refused instead of being merged blindly.
* Every command accepts ``--dry-run``.

``examples/publications`` holds the two publications that created this seed
content; replaying them on the bare structure reproduces ``docs/learn-ai`` byte
for byte (a test checks this).

Pictures, recordings, films and documents
-----------------------------------------

The repository of the site holds texts and records. Files have a place of their
own, and a record only names the file, so a move to another place changes no
record. Where the places are follows from ``repository_url`` in ``site.toml``:

=========  ==================================================================
Kind       Place for a site at ``https://github.com/lab/course``
=========  ==================================================================
image      ``https://github.com/lab/course-image``
audio      ``https://github.com/lab/course-audio``
document   ``https://github.com/lab/course-document``
video      YouTube shows it, ``lab/course-video`` on Hugging Face keeps it
=========  ==================================================================

Create a repository when the first file needs it, and make it public, because
readers load the files from there. Then add a file to your copy of it:

.. code-block:: bash

   git clone https://github.com/lab/course-image ../course-image
   PYTHONPATH=vendor python -m _sphinx_ext._sphinx_ai_learn._media_cli add plot.png \
       --root docs/learn-ai --to ../course-image --title "Three samples of a process" \
       --about topic-gaussian-processes --license CC-BY-4.0 --alt "Three curves"

The command stores the file under the fingerprint of its content, writes a
receipt beside it, and adds the record. A second run with the same file changes
nothing. Commit and push both repositories.

A small site can keep its files with its pages. Name a folder below ``docs`` in
``site.toml``, and use ``--to docs/_static/media``:

.. code-block:: toml

   [media_store]
   image = "/_static/media"

Name a place also for a GitLab group in a group and for a server of your own,
because no place follows from their address. ``["github", "huggingface"]``
names a main place and a copy.

Starting from an empty catalogue
--------------------------------

Delete the record folders (``topics/2*``, ``sources/2*``, ``open-problems/2*``),
keep the structure pages and the prompt and skill definitions, then create your
own records with ``new``.
