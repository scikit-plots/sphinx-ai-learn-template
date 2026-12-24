Backup of what readers answer
=============================

When you merge a rating or an answer to "Was this page helpful?", it becomes a
file of your repository. The workflow **Feedback backup** keeps a second copy.
It is part of the template and stays off until you switch it on.

.. contents:: On this page
   :local:
   :depth: 1

Names
-----

You write no name anywhere: they follow from your repository.

.. list-table::
   :header-rows: 1
   :widths: 50 50

   * - Your answers are in
     - The backup is
   * - your site, ``owner/repo`` (as in this template)
     - ``owner/repo-feedback-backup``
   * - a repository of their own, ``owner/repo-feedback``
     - ``owner/repo-feedback-backup``

For the second case add ``"from": "github"`` to the store in
``.github/feedback-backup.json``, and name the files in that repository.

For users: switch it on in five steps
-------------------------------------

1. **Create an empty repository** ``owner/repo-feedback-backup``. Private is
   fine.

2. **Make a key** that can write to this repository and to nothing else. On
   GitHub: a fine-grained token, *Only select repositories*, *Contents: Read and
   write*.

3. **Store it.** In your site's repository open *Settings > Environments > New
   environment*, name it ``feedback-backup`` and limit it to the branch ``main``.
   Add the variable ``BACKUP_TO`` with the value ``github``, and the secret
   ``BACKUP_GITHUB_KEY`` with the key.

4. **Try it.** *Actions > Feedback backup > Run workflow*. The first run only
   compares and shows a table. Run it again with *Only compare* switched off.

5. **Let it run every night.** *Settings > Secrets and variables > Actions >
   Variables*: ``FEEDBACK_BACKUP_NIGHTLY`` with the value ``true``.

Other platforms
---------------

Write the platform into ``BACKUP_TO`` and add its key. For two backups write
both words, for example ``github huggingface``.

.. list-table::
   :header-rows: 1
   :widths: 30 70

   * - Word
     - Secret with the key
   * - ``github``
     - ``BACKUP_GITHUB_KEY``
   * - ``huggingface`` (a dataset)
     - ``BACKUP_HUGGINGFACE_KEY``
   * - ``gitlab``
     - ``BACKUP_GITLAB_KEY``
   * - ``bitbucket``
     - ``BACKUP_BITBUCKET_KEY``
   * - ``codeberg``
     - ``BACKUP_CODEBERG_KEY``

A backup on another platform also helps when the first platform is away. One
beside your site helps only against a mistake. Compare by hand before you rely
on a platform.

When something happens
----------------------

.. list-table::
   :header-rows: 1
   :widths: 40 60

   * - What
     - What to do
   * - Somebody takes an answer back
     - Remove the file in your site, then run the workflow by hand with *Remove
       for good*. The backup gets a new history without it.
   * - The answers of your site were deleted by mistake
     - Copy them back from the backup. A run never deletes there by itself.
   * - ``the key BACKUP_GITHUB_KEY is not set``
     - See step 3. The name of the environment must be ``feedback-backup``.
   * - A line of the table says ``FAILED``
     - The other lines were copied. The next run tries that one again.

For developers
--------------

``tools/feedback_backup.py`` does the work with Git and the standard library; its
first lines explain every word. Names and files are in
``.github/feedback-backup.json``. If you change ``content_root`` in ``site.toml``,
change the folder ``docs/learn-ai`` there as well.
