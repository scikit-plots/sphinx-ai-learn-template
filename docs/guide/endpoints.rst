AI endpoints, models and keys
=============================

The site is static HTML. With ``runtime = "endpoint"`` (the Learn studios) or
``runtime = "assistant"`` (the studios plus the AI Assistant chat panel), the
readers' browsers send AI requests to **one proxy that you name** in
``[endpoint]``. The proxy holds the provider keys and decides which provider
serves which model.

The one rule: keys live on the proxy
------------------------------------

A docs build executes ``conf.py`` and can write anything it reads into the
published HTML, and a browser cannot keep a secret. So a provider key (Nebius,
OpenAI, Hugging Face) is **never** a ``site.toml`` value, a ``conf.py`` value or
a build environment variable (Read the Docs or CI). It is a secret of the proxy
deployment only. The build reads one AI-related value, the proxy's **public**
base URL.

The build enforces this. It refuses:

* a ``site.toml`` setting whose name reads as a credential (``api_key``,
  ``hf_token``, ...);
* a base URL with credentials, a query string or a fragment, or one that is
  not ``https://`` (``http://`` is allowed for ``localhost`` and ``127.0.0.1``);
* an endpoint while ``runtime = "none"``, which sends no requests, so the
  setting would be silently unused.

Its error messages never repeat the rejected value, so a pasted key does not
end up in CI logs.

What you need, by setup
-----------------------

The proxy is one app (``_hf_spaces_proxy`` in scikit-plots). It serves the
studios and the chat panel through the same routes, and one deployment can
serve one site or several.

.. list-table::
   :header-rows: 1
   :widths: 28 36 36

   * - Setup
     - What to set
     - What must already exist
   * - No AI
     - Nothing (``runtime = "none"``)
     - Nothing
   * - Read the Docs + an existing proxy
     - ``AI_LEARN_RUNTIME`` and ``AI_PROXY_BASE`` in the Read the Docs
       project's environment variables (or ``runtime`` and ``base`` in
       ``site.toml``)
     - A running proxy whose ``ALLOWED_ORIGINS`` includes your site's origin.
       The project's shared Space trusts only the project's own sites, so a
       clone on its own domain is refused there
   * - Read the Docs + your own proxy
     - The same, pointing at your proxy
     - Your deployment of ``_hf_spaces_proxy`` (for example a Hugging Face
       Space) with the provider key as its secret and ``ALLOWED_ORIGINS`` set
       to your site's origin
   * - Studios + chat panel on one site
     - ``runtime = "assistant"`` and the ``assistant`` profile; the same base
     - The same proxy: the template points the panel at
       ``<base>/v1/chat/completions``, and the studios use the panel's proxy

The env var alone is never enough: it only says where requests go. Run
``python tools/proxy_check.py --origin <site origin>`` to see whether the
proxy will answer your site.

Paying for models safely
------------------------

A proxy whose source is public is probed for free model access. The
scikit-plots proxy therefore starts with real (billed) models **paused**:

* ``PAID_ACCESS_MODE=window`` (default): standby until the owner opens a window
  of N minutes with the ``PROXY_ADMIN_TOKEN`` secret; it closes by itself.
  ``open`` keeps real models always on.
* ``PAID_REQUESTS_PER_DAY``: one daily cap for the whole deployment.
* ``PAID_REQUESTS_REQUIRE_ORIGIN`` (default on): scripts with no browser
  origin are refused.
* ``ALLOWED_MODELS``: only the models you choose.

Stub models are never paused or counted, so the site's test path always works.
``python tools/proxy_check.py`` shows the policy in force (row ``access``).

Two independent choices
-----------------------

.. list-table::
   :header-rows: 1
   :widths: 30 70

   * - Choice
     - Options
   * - What runs in the page (``[ai_learn] runtime``)
     - ``"none"``: a static catalogue, no requests (default).
       ``"endpoint"``: the in-browser Learn studios with their own model menu;
       nothing extra to vendor or install. Needs ``[endpoint]``.
       ``"assistant"``: the studios plus the AI Assistant chat panel (the
       assistant profile, see :doc:`customizing`).
   * - Where requests go (``[endpoint]``)
     - No endpoint: only with ``"none"``, or ``"assistant"`` with its API mode off.
       Your proxy: its stub models (no provider, no key), any OpenAI-compatible
       text provider behind it, and the media generators configured on it.

The hosting (Read the Docs, GitHub Pages, your own server) only changes where
you set ``AI_PROXY_BASE``.

``[endpoint]`` in ``site.toml``
-------------------------------

.. code-block:: toml

   [endpoint]
   base = "https://<owner>-<space>.hf.space"   # or set AI_PROXY_BASE
   models = ["<model-id>", "<model-id>"]        # what the proxy routes
   stub_models = true                           # the proxy's diagnostics

``models`` are the proxy's ``ALLOWED_MODELS``. An empty list shows only the stub
models, which is the quickest way to try the studios. A non-empty
``AI_PROXY_BASE`` replaces ``base`` for one build.

Which proxy
-----------

The proxy is ``_sphinx_ai_assistant/_hf_spaces_proxy`` in scikit-plots
(``Dockerfile`` and ``README.md`` included). The assistant profile vendors it,
at ``vendor/_sphinx_ext/_sphinx_ai_assistant/_hf_spaces_proxy``; with
``runtime = "endpoint"``, take it from the scikit-plots commit named in
``sphinx-ext.lock.json`` so browser code and server match. It runs as a free
CPU Docker Space on
Hugging Face or anywhere a container runs, and listens on port 7860.

The proxy accepts browser requests only from the origins it lists. Its
built-in list names only the scikit-plots sites, so **your site's origin must
be added** on your proxy:

.. code-block:: text

   ALLOWED_ORIGINS=https://<project>.readthedocs.io
   ALLOWED_ORIGINS_MODE=replace

Recipes
-------

Try the studios with stub models (no provider key)
   Deploy the proxy with no provider settings (stub models are on by default).
   Set ``ALLOWED_ORIGINS`` for your site. In ``site.toml``, set
   ``runtime = "endpoint"`` and ``base``, and leave ``models`` empty: the
   studios list what the proxy advertises, stub models included.

Read the Docs plus a Hugging Face Space plus Nebius (text)
   1. On the Space, as a **secret**: ``BACKEND_AUTH_TOKEN`` = your Nebius API
      key.
   2. As **variables**:
      ``BACKEND_URL=https://api.tokenfactory.nebius.com/v1/chat/completions``
      (the proxy posts to this exact URL, so it is the chat route, not the API
      base), ``ALLOWED_MODELS`` = the model ids you want (as your Nebius
      account lists them), plus the two ``ALLOWED_ORIGINS`` settings above.
   3. In the Read the Docs project settings, under *Environment variables*:
      ``AI_PROXY_BASE=https://<owner>-<space>.hf.space``. The value is not a
      secret, so pull-request builds may see it.
   4. In ``site.toml``: ``runtime = "endpoint"`` (or ``"assistant"`` for the
      chat panel too). List the same ids in ``models``, or leave it empty to
      offer what the proxy advertises.

   :doc:`nebius` walks through this recipe in detail, with the live model list.

   Nebius Token Factory serves text models through an OpenAI-compatible API,
   which the chat, text and document studios use. It does not serve images:
   its text-to-image models were retired in April 2026. The image and
   whiteboard studios need an image generator configured on the proxy (see
   below).

Work on your own machine
   Run the proxy locally, add ``LOCAL_DEV_ORIGINS=http://127.0.0.1:8000`` to it,
   and build with ``AI_PROXY_BASE=http://127.0.0.1:7860 make html``.
   :doc:`offline` covers building and running with no network, and intranet
   sites.

What each studio needs from the proxy
-------------------------------------

.. list-table::
   :header-rows: 1
   :widths: 30 70

   * - Studio
     - Proxy capability
   * - Chat, text, document
     - A chat model: a stub, an OpenAI-compatible provider behind
       ``BACKEND_URL`` (for example Nebius), or Hugging Face inference.
   * - Image, whiteboard
     - An image generator. The stub generator is for tests. For real output, set
       ``PROVIDER_ARTIFACT_OUTPUT_ADAPTERS`` on the proxy: ``openai`` (OpenAI
       images) or ``compatible`` (any OpenAI-images-compatible URL you name with
       ``PROVIDER_ARTIFACT_IMAGE_URL`` and ``PROVIDER_ARTIFACT_IMAGE_MODEL``; the
       key, if any, is ``PROVIDER_ARTIFACT_IMAGE_TOKEN``, a proxy secret). See
       "Image output from a compatible endpoint" in the proxy's ``README.md``.
   * - Audio, video
     - Generators configured on the proxy; video has a test mode
       (``VIDEO_GENERATION_MODE=stub``). See the proxy's ``README.md``.

The proxy's ``/health`` route reports what it can do. Check it after a
deployment, before you point a site at it.

.. code-block:: bash

   python tools/proxy_check.py --origin https://<project>.readthedocs.io

It calls the proxy the way a reader's browser will and prints one row per
check: the URL passes the build's rules, ``/health`` answers, each studio's
state and preferred backend, every id in ``models`` is routed, and the origin
is allowed (CORS). It exits 1 when a check fails, and needs no key.

:doc:`models` shows this site's configuration and, in the browser, the
proxy's live catalog (the ``ai-learn-models`` directive; put it on any page).
