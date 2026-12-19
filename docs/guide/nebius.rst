Nebius Token Factory
====================

`Nebius Token Factory`_ hosts open models behind an OpenAI-compatible API. This
page shows how to put it behind your site's AI proxy, so readers' studios
(chat, text, documents) generate with Nebius models while the key stays on the
proxy. Read :doc:`endpoints` first: it explains the proxy and the site settings.

.. contents:: On this page
   :local:
   :depth: 1

What it can and cannot do
-------------------------

.. list-table::
   :header-rows: 1
   :widths: 35 65

   * - Studio
     - With Nebius behind the proxy
   * - Chat, text, document
     - Yes: these use chat models.
   * - Image, whiteboard
     - No. Token Factory disabled its text-to-image API on 2026-04-13
       (`deprecation notice`_). Configure a separate image generator on the
       proxy, or use its stub generator for testing.
   * - Audio, video
     - Not through Token Factory; use the proxy's own generators.

For users: connect a site in five steps
---------------------------------------

1. **Create a key** in the Token Factory console (`quickstart`_). Treat it as
   a password: it goes only into the proxy's secrets.

2. **Configure the proxy** (for example your Hugging Face Space), see the
   proxy's ``README.md`` for every setting:

   .. code-block:: text

      # Secret
      BACKEND_AUTH_TOKEN=<your Nebius API key>
      # Variables
      BACKEND_URL=https://api.tokenfactory.nebius.com/v1/chat/completions
      BACKEND_RESOURCE_ADAPTER=nebius
      BACKEND_MODEL_CATALOG=live
      ALLOWED_ORIGINS=https://<project>.readthedocs.io
      ALLOWED_ORIGINS_MODE=replace
      # Cost and abuse (the Space's code is public)
      PROXY_ADMIN_TOKEN=<long random secret>   # Secret: opens real models for N minutes
      PAID_REQUESTS_PER_DAY=300                 # optional hard cap for the whole Space
      ALLOWED_MODELS=<cheap ids>                # optional: only these models

   Real models start **paused** (standby). Open the Space in a browser, sign
   in under **Owner** with ``PROXY_ADMIN_TOKEN`` and click 15-60 minutes (or
   ``POST /admin/paid-access {"minutes": N}`` with that bearer), or set
   ``PAID_ACCESS_MODE=open`` together with a daily cap. Stub models always
   work. :doc:`ai-step-by-step` walks through it.

   ``BACKEND_URL`` is the **chat route**, not the API base: the proxy posts to
   it exactly. ``BACKEND_MODEL_CATALOG=live`` makes the proxy accept the models
   your account lists right now (it reads the models list at startup and every
   10 minutes), so you never maintain a model list by hand. To offer only some
   of them, also set ``ALLOWED_MODELS=<id>,<id>``.

3. **Point the site at the proxy**: in Read the Docs set
   ``AI_LEARN_RUNTIME=endpoint`` and
   ``AI_PROXY_BASE=https://<owner>-<space>.hf.space`` (both public, not
   secrets), or set ``[ai_learn] runtime = "endpoint"`` in ``site.toml``.
   Leave ``[endpoint] models`` empty to offer what the proxy lists.

4. **Check the proxy** from your machine, before the site:

   .. code-block:: bash

      python tools/proxy_check.py --base https://<owner>-<space>.hf.space \
        --origin https://<project>.readthedocs.io

   ``health`` and ``cors`` should pass and ``catalog:text`` should be
   ``live``; ``catalog:image`` warns, because Nebius has no image
   generation. The tool sends no key.

5. **Check the site**: open :doc:`models` on the built site. The live catalog
   should list ``text`` as ``live`` with Nebius model ids, and ``image`` as
   ``unavailable`` (or ``test`` with the stub generator). In the browser's
   network panel, requests go to the proxy with no CORS error and carry no
   key.

Use a separate Space to try Nebius. Repointing a Space that already serves a
site changes what that site uses, and ``ALLOWED_ORIGINS_MODE=replace`` drops
the Space's built-in origins.

If something fails
   ``cors`` fails: the origin in ``ALLOWED_ORIGINS`` is missing or differs (no
   trailing slash, exact scheme and host). The model catalog stays
   ``pending`` or ``failed``: the key is wrong or the Space cannot reach Token
   Factory; the Space log names the error type, never the key. A model
   answers 404: it was retired; keep ``[endpoint] models`` empty so the live
   list stays current.

For developers: how it works
----------------------------

Request path
   The reader's browser sends ``POST <proxy>/v1/chat/completions`` with a model
   id and the page context, without credentials. The proxy validates the
   request, adds ``Authorization: Bearer <BACKEND_AUTH_TOKEN>`` and forwards it
   to ``BACKEND_URL``. The site and the reader's browser never see the key.

The live model list
   With ``BACKEND_MODEL_CATALOG=live`` the proxy reads ``GET .../v1/models``
   (the `models list`_), keeps only models whose output is text (embedding,
   rerank and image models are skipped), at most 256, and refreshes it every
   ``BACKEND_MODEL_CATALOG_TTL`` seconds (default 600). Before the first
   successful read it accepts no model (fail closed); after a failed refresh it
   keeps the last good list. ``/health`` reports
   ``capabilities.model_catalog`` (state, count, age) without the URL, key or
   ids.

Retired models
   Token Factory retires models regularly, with notice (`deprecated models`_;
   2026 retirements were on 13 April, 22 June and 31 August). A model removed
   since the proxy's last refresh fails at Nebius; after the next refresh the
   proxy refuses it with ``PROXY_MODEL_NOT_ALLOWED``. Keep sites model-agnostic:
   leave ``[endpoint] models`` empty, or list ids you re-check when a notice
   arrives.

Provider identity
   ``BACKEND_RESOURCE_ADAPTER=nebius`` makes the proxy's generation catalog
   name ``nebius`` for text and document, which the :doc:`models` page shows.
   Uploaded files are passed as text context only; image input stays off until
   a model is opted in on the proxy.

Try it without a key
   Run the proxy with no ``BACKEND_URL``: its stub models (``stub/echo`` and
   others) answer without any provider, so you can build and test the site and
   the studios first, then add Nebius.

Checklist before publishing
---------------------------

* The key is a proxy **secret**; ``site.toml``, ``conf.py`` and the Read the
  Docs environment hold only ``AI_PROXY_BASE`` (the build refuses settings
  named like keys).
* ``BACKEND_URL`` ends in ``/chat/completions``.
* ``ALLOWED_ORIGINS`` lists your site's exact origin.
* ``/health`` shows ``model_catalog.state`` ``ready`` and a non-zero count.
* The :doc:`models` page shows the text models you expect.

.. note::

   ``BACKEND_RESOURCE_ADAPTER=nebius`` and ``BACKEND_MODEL_CATALOG`` need a
   proxy built from scikit-plots with the live model list (pull request
   #1190 and later). An older proxy still works with ``BACKEND_URL``,
   ``BACKEND_AUTH_TOKEN`` and a fixed ``ALLOWED_MODELS``.

.. _Nebius Token Factory: https://docs.tokenfactory.nebius.com/
.. _quickstart: https://docs.tokenfactory.nebius.com/quickstart
.. _models list: https://docs.tokenfactory.nebius.com/api-reference/examples/list-of-models
.. _deprecated models: https://docs.tokenfactory.nebius.com/deprecation/deprecated-models
.. _deprecation notice: https://docs.tokenfactory.nebius.com/other-capabilities/deprecation-info
