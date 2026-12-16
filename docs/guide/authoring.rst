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

Starting from an empty catalogue
--------------------------------

Delete the record folders (``topics/2*``, ``sources/2*``, ``open-problems/2*``),
keep the structure pages and the prompt and skill definitions, then create your
own records with ``new``.
