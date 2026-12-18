Offline, local and intranet sites
=================================

The site is static HTML, and its AI features talk to a proxy that you run. So
the same template works on a laptop with no network, inside a company network,
or published on Read the Docs. This page says what each case needs.

.. list-table::
   :header-rows: 1
   :widths: 24 38 38

   * - Where readers are
     - Build and host
     - AI features
   * - One machine, no network
     - Build from a local wheelhouse; open the HTML from disk
     - ``runtime = "none"``, or a proxy on ``127.0.0.1`` with stub models or a
       local model
   * - An intranet
     - Any internal web server, or the ``Dockerfile`` image
     - A proxy on the intranet behind **https**
   * - The public web
     - Read the Docs, GitHub Pages or your own server
     - A public proxy such as a Hugging Face Space (:doc:`endpoints`)

Build without a network
-----------------------

The extension code is vendored in ``vendor/_sphinx_ext`` and checked against
``sphinx-ext.lock.json``, so a build downloads nothing. Only the Python
packages need fetching, and that can happen once, on a machine with network:

.. code-block:: bash

   # with network: collect every wheel the build needs
   python -m pip download -r requirements/docs.txt -d wheelhouse

   # without network: install only from that folder
   python -m pip install --no-index --find-links wheelhouse -r requirements/docs.txt
   python -m sphinx -b html -W --keep-going docs docs/_build/html

Add ``requirements/media.txt`` or ``requirements/assistant.txt`` to both
commands when ``site.toml`` turns those features on. The container image
(``docker build -t learn-site .``) does the same once; after that,
``docker run`` builds with no network.

Read the site without a network
-------------------------------

The built pages load their scripts, styles and fonts from the output folder.
Links to outside pages stay links, and they only need a network when a reader
follows one. Open ``docs/_build/html/index.html`` directly, or serve the folder:

.. code-block:: bash

   python -m http.server 8000 --bind 127.0.0.1 --directory docs/_build/html

AI features without a network
-----------------------------

``runtime = "none"``
   The pages make no AI requests at all. This is the safe choice for a site
   that must never call out.

A proxy on the same machine
   The proxy runs without any provider key. Its stub models (``stub/...``,
   ``STUB_ENABLED=true`` by default) answer every studio deterministically, so
   you can check the whole workflow:

   .. code-block:: bash

      # in the proxy's folder (scikit-plots:
      # scikitplot/_externals/_sphinx_ext/_sphinx_ai_assistant/_hf_spaces_proxy)
      LOCAL_DEV_ORIGINS=http://127.0.0.1:8000 \
        uvicorn app:app --host 127.0.0.1 --port 7860

      # in this site
      AI_PROXY_BASE=http://127.0.0.1:7860 make html

   Keep ``models = []`` and ``stub_models = true`` in ``[endpoint]`` so the
   studios offer only the stub models. The proxy's default model namespace
   points at a hosted Space, which needs a network.

   For real answers with no network, run a model server on the same machine
   and point the proxy's ``BACKEND_URL`` at its chat route, for example
   ``http://localhost:12434/engines/llama.cpp/v1/chat/completions`` (see
   "Path 1 — Local / custom backend" in the proxy's ``README.md``). Then list
   the model ids in ``models``.

   Images work the same way: an image server on the same machine or network
   that answers ``POST .../images/generations`` with base64 images. Because
   the address is private, the proxy needs an explicit opt-in:

   .. code-block:: bash

      PROVIDER_ARTIFACT_OUTPUT_ADAPTERS=compatible
      PROVIDER_ARTIFACT_IMAGE_ALLOW_PRIVATE=true
      PROVIDER_ARTIFACT_IMAGE_URL=http://localhost:8000/v1/images/generations
      PROVIDER_ARTIFACT_IMAGE_MODEL=<model id>

   With the opt-in, plain ``http`` is accepted for ``localhost``, private
   addresses and one-word intranet names (``http://imagegen:8000/...``).
   Public hosts still need ``https``, and link-local addresses (cloud metadata
   services) are always refused.

The build accepts ``http://`` only for ``localhost`` and ``127.0.0.1``. Every
other proxy address must be ``https://``.

An intranet
-----------

Readers' browsers send the AI requests, not the build. So the proxy must be
reachable from the readers' machines, and every name below is an intranet name:

1. Serve the proxy over **https** with a certificate the readers' machines
   trust (an internal CA is fine). The build refuses ``http://`` to anything
   but loopback, and a page served over https cannot call an http proxy.
2. On the proxy: ``ALLOWED_ORIGINS=https://docs.intranet.example`` (the site's
   origin) and ``ALLOWED_ORIGINS_MODE=replace``. In ``replace`` mode only your
   origins are trusted, not the project's bundled ones.
3. Keep provider keys, if any, as the proxy's secrets. A model server inside
   the network needs no outside key.
4. Build with ``AI_PROXY_BASE=https://ai-proxy.intranet.example``.

Read the Docs
-------------

Read the Docs builds this repository with no network inputs
(``.readthedocs.yaml``) and the same strict gate as CI.

- Set ``AI_PROXY_BASE`` under the project's *Environment variables*. It is a
  public URL, not a secret, so pull-request builds may see it.
- Never put a provider key there: whatever the build reads can end up in the
  HTML.
- Add the site's origin (``https://<project>.readthedocs.io``, or your custom
  domain) to the proxy's ``ALLOWED_ORIGINS``.
- A public site can point at an intranet proxy. The AI features then work only
  for readers inside that network; everyone else sees the pages without AI.

Checklist
---------

``python tools/proxy_check.py --origin <site origin>`` (or
``make proxy-check ORIGIN=<site origin>``) runs the first four network checks
for you, from the machine you run it on.

- ``python tools/sphinx_ext_vendor.py check`` passes: the vendored code matches
  the lock.
- The build succeeds with no network, from the wheelhouse.
- The proxy's ``/health`` lists the models and generators you expect.
- ``ALLOWED_ORIGINS`` holds exactly the origins readers use.
- No key appears in ``site.toml``, the build settings or the HTML.
