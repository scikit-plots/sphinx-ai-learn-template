Turn on the AI features, step by step
=====================================

This page assumes no coding and no Hugging Face experience. Everything happens
in a web browser. Plan about 30 minutes the first time.

What you will end up with
-------------------------

- Your copy of this template, published on **Read the Docs** (free hosting
  for documentation).
- A small **AI proxy** running on **Hugging Face Spaces** (free hosting for
  small apps). The pages talk to it; it talks to the AI provider.
- Optionally, real AI answers from **Nebius Token Factory** (a paid AI
  provider, billed per use by Nebius).

Words you will see
------------------

Site
   Your published pages, for example ``https://my-course.readthedocs.io``.
Origin
   The start of the site's address, up to the first ``/`` after the name:
   ``https://my-course.readthedocs.io``. No ``/en/latest/``, no ending ``/``.
Proxy
   The small app between your pages and the AI provider. It keeps the
   provider key secret.
Space
   An app hosted on Hugging Face. Your proxy runs in one.
Variable and secret
   Settings you type into a website. A *variable* can be public (an address).
   A *secret* is hidden (a key). **A key only ever goes into a secret of your
   Space**, never into GitHub, Read the Docs or a file.
Stub model
   A test model built into the proxy. It answers instantly with fixed text,
   costs nothing, and shows that everything is wired up.

Choose how far to go
--------------------

.. list-table::
   :header-rows: 1
   :widths: 30 35 35

   * - You want
     - Do these parts
     - Cost
   * - Just the pages, no AI
     - Part 1
     - Free
   * - AI features with test answers
     - Parts 1, 2, 3 and 4
     - Free
   * - Real AI answers
     - Parts 1 to 5
     - Nebius usage

Part 1: publish your copy
-------------------------

1. Sign in to `GitHub <https://github.com>`_ (create a free account if you
   have none).
2. Open https://github.com/scikit-plots/sphinx-ai-learn-template and click
   **Use this template**, then **Create a new repository**. Give it a name and
   click **Create repository**.
3. Sign in to `Read the Docs <https://app.readthedocs.org>`_ with your GitHub
   account.
4. Click **Add project**, choose the repository you just created, and follow
   the prompts. The first build starts by itself.
5. When the build is green, click **View docs**. Write down the **origin** of
   the address you see (for example ``https://my-course.readthedocs.io``).
   You need it in Part 2.

Part 2: create your AI proxy on Hugging Face
--------------------------------------------

1. Sign in to `Hugging Face <https://huggingface.co>`_ (create a free account
   if you have none).
2. Get the proxy files: open https://github.com/scikit-plots/scikit-plots,
   click **Code**, then **Download ZIP**, and unzip it on your computer.
   The proxy is the folder
   ``scikitplot/_externals/_sphinx_ext/_sphinx_ai_assistant/_hf_spaces_proxy``.
3. On Hugging Face click your picture, then **New Space**.

   - **Space name**: anything, for example ``my-course-ai``.
   - **SDK**: **Docker**, then **Blank**.
   - **Hardware**: the free CPU option.
   - **Visibility**: **Public** (readers' browsers must reach it; your key
     stays secret either way).

   Click **Create Space**.
4. In the new Space open **Files**, click **Add file**, then **Upload files**.
   Drag in **everything inside** the ``_hf_spaces_proxy`` folder: the files
   (``Dockerfile``, ``README.md``, ``app.py``, ``requirements.lock`` and the
   rest) and the folders (``_utils``, ``_providers`` and the rest). Replace the
   Space's own ``README.md`` when asked. Click **Commit changes**.
5. Open **Settings**, scroll to **Variables and secrets**, and add two
   **variables** (**New variable**):

   .. list-table::
      :header-rows: 1
      :widths: 35 65

      * - Name
        - Value
      * - ``ALLOWED_ORIGINS``
        - your origin from Part 1, for example ``https://my-course.readthedocs.io``
      * - ``ALLOWED_ORIGINS_MODE``
        - ``replace``

6. Wait until the Space says **Running** (the first start takes a few
   minutes). Your proxy's address is
   ``https://<your-user-name>-<space-name>.hf.space``, for example
   ``https://alex-my-course-ai.hf.space``. You can also find it in the Space's
   **⋮** menu under **Embed this Space** (*Direct URL*). Write it down.
7. Open that address with ``/health`` at the end. You should see
   ``"status": "ok"``.

Part 3: connect the site to the proxy
-------------------------------------

1. In Read the Docs open your project, then **Settings**, then **Environment
   variables**.
2. Add two variables:

   .. list-table::
      :header-rows: 1
      :widths: 35 65

      * - Name
        - Value
      * - ``AI_LEARN_RUNTIME``
        - ``endpoint``
      * - ``AI_PROXY_BASE``
        - your proxy's address from Part 2, for example
          ``https://alex-my-course-ai.hf.space``

   Both are public values, so you may let pull-request builds see them.

   .. important::

      Set **both** variables, and give both the same pull-request setting
      (*Public* / *Expose to pull requests* on, or off, for both). The build
      stops with an error when ``AI_LEARN_RUNTIME`` is ``endpoint`` but
      ``AI_PROXY_BASE`` is missing, and also when ``AI_PROXY_BASE`` is set but
      the runtime is still ``none``. That is on purpose: a site that would
      silently ship without its AI is caught before publishing. With neither
      variable set, the site builds without AI.

      For this template itself the page is
      https://app.readthedocs.org/dashboard/sphinx-ai-learn-template/environmentvariables/
      with ``AI_LEARN_RUNTIME = endpoint`` and
      ``AI_PROXY_BASE = https://scikit-plots-ai.hf.space``.
3. Open **Builds** and click **Build version**. Wait until it is green.

You did not edit any file: ``site.toml`` keeps ``runtime = "none"``, and the
two variables switch the AI on for this Read the Docs project only.

Part 4: check that it works
---------------------------

1. Open your site and go to **Contributor guide**, then **Models and
   endpoints on this site**. The live table should list ``text`` and the
   other studios with a state (``test`` means stub models, which is expected
   now).
2. Open a creation page of the Learn hub, for example
   ``<your site>/learn-ai/topic-prompts/new.html``, pick a ``stub/...`` model
   and generate. You should get a result at once.

If something is wrong, see `If something does not work`_ below.

Part 5: real AI answers with Nebius
-----------------------------------

1. Create a key in the `Nebius Token Factory
   <https://docs.tokenfactory.nebius.com/quickstart>`_ console. Copy it; you
   will paste it only once, in the next step.
2. In your Space: **Settings**, **Variables and secrets**.

   Add one **secret** (**New secret**):

   .. list-table::
      :header-rows: 1
      :widths: 35 65

      * - Name
        - Value
      * - ``BACKEND_AUTH_TOKEN``
        - your Nebius key

   Add three **variables**:

   .. list-table::
      :header-rows: 1
      :widths: 35 65

      * - Name
        - Value
      * - ``BACKEND_URL``
        - ``https://api.tokenfactory.nebius.com/v1/chat/completions``
      * - ``BACKEND_RESOURCE_ADAPTER``
        - ``nebius``
      * - ``BACKEND_MODEL_CATALOG``
        - ``live``
      * - ``ALLOWED_MODELS``
        - optional: the model ids you allow, comma separated. Pick a few cheap
          ones from the Nebius model catalog; leave it out to allow every
          model your account lists.
      * - ``PAID_REQUESTS_PER_DAY``
        - optional: most real-model requests per day for the whole Space,
          for example ``300``. Past it readers get a polite "budget used up"
          message and test models keep working.

3. **Real models start paused.** Your Space is public and its code is public,
   so by default it refuses every request that would cost you money until you
   switch it on for a while. Add one more **secret**:

   .. list-table::
      :header-rows: 1
      :widths: 35 65

      * - Name
        - Value
      * - ``PROXY_ADMIN_TOKEN``
        - a long random password only you know (at least 32 characters, many
          different ones). A password manager can generate one.

   Then switch real models on, all in the browser:

   a. Open your Space's address (``https://<your-proxy>.hf.space``). You see a
      status page: each studio, and **Real models: standby**.
   b. Under **Owner**, paste your ``PROXY_ADMIN_TOKEN`` and click **Sign in**.
      The page keeps it in memory only; reloading the page forgets it.
   c. Click **60 min** (or 15, 30, 45). The state becomes *active* and shows
      the minutes left; **Close now** pauses real models again at once. They
      also pause by themselves when the time is up.
   d. Below the buttons, **Settings** lists anything risky in red or orange
      (for example a missing daily cap). Tick *show all settings* to see
      every row; **Usage** and **Recent events** show what was used.

   If your Space still shows plain JSON, it runs an older proxy: copy the
   ``_hf_spaces_proxy`` folder from scikit-plots again (Part 2, step 4), or
   use this one command from any computer with ``curl``:

   .. code-block:: bash

      curl -X POST https://<your-proxy>.hf.space/admin/paid-access \
        -H "Authorization: Bearer <your PROXY_ADMIN_TOKEN>" \
        -H "Content-Type: application/json" -d '{"minutes": 60}'

   To keep real models always on instead, set the variable
   ``PAID_ACCESS_MODE`` to ``open``, and then do set ``PAID_REQUESTS_PER_DAY``:
   it is what limits your bill.
4. The Space restarts by itself. After a minute, open
   ``<your proxy address>/health`` again: the text section should say
   ``"state": "live"`` and list Nebius model names.
5. Rebuild your site on Read the Docs (**Builds**, **Build version**) and open
   **Models and endpoints on this site** again: ``text`` now shows ``live``.

Nebius has no image generation, so the image and whiteboard studios keep
showing ``test``. :doc:`endpoints` explains how to add an image service.

If something does not work
--------------------------

.. list-table::
   :header-rows: 1
   :widths: 40 60

   * - What you see
     - What to do
   * - The Read the Docs build fails with
       ``needs the AI proxy's public URL``
     - ``AI_LEARN_RUNTIME`` is set but ``AI_PROXY_BASE`` is missing or empty
       (or hidden from pull-request builds). Add it on the project's
       **Settings**, **Environment variables** page.
   * - The build fails with ``AI_LEARN_RUNTIME must be one of``
     - Use exactly ``none``, ``endpoint`` or ``assistant``, in lower case.
   * - The build fails with ``an AI endpoint is set`` ``... runtime = 'none'``
     - ``AI_PROXY_BASE`` is set but ``AI_LEARN_RUNTIME`` is not (often: only one
       of the two is exposed to pull-request builds). Set both, with the same
       setting.
   * - Studios say real models are **paused by the site owner**
     - Expected: the Space is in standby. Open a window (Part 5, step 3) or
       set ``PAID_ACCESS_MODE=open`` with a daily cap.
   * - Studios say the **daily budget is used up**
     - ``PAID_REQUESTS_PER_DAY`` was reached; it resets within 24 hours. Test
       (``stub/...``) models keep working.
   * - The Space page says **Owner token required** after Sign in
     - The token you pasted differs from the ``PROXY_ADMIN_TOKEN`` secret
       (copy it again, without spaces), or the secret is shorter than 32
       characters or too simple, so the Space ignores it: its log names
       ``PROXY_ADMIN_TOKEN_TOO_SHORT`` or ``..._TOO_SIMPLE``.
   * - Your own command or the Space page gets **429 locked**
     - Someone sent many wrong passwords. Restart the Space from its
       **Settings**; that clears the lock.
   * - The build fails with ``must be an https:// URL``
     - Check ``AI_PROXY_BASE``: it starts with ``https://`` and has nothing
       after ``.hf.space``.
   * - The Space shows **Build error** or **Runtime error**
     - Open its **Logs**. Usually a file is missing: upload the whole content
       of ``_hf_spaces_proxy`` again, folders included.
   * - The pages say the AI is unavailable, and the browser's console mentions
       **CORS**
     - ``ALLOWED_ORIGINS`` in the Space must equal your origin exactly:
       ``https://``, the name, nothing after it.
   * - ``/health`` works but ``text`` is ``failed`` or ``pending`` after Part 5
     - The Nebius key is wrong or expired; create a new one and replace the
       secret. The logs name the error, never the key.
   * - A model answers *not found*
     - Nebius retired it. The live list updates by itself within 10 minutes.
   * - You pasted a key somewhere else by mistake
     - Delete it there, then revoke it in the Nebius console and create a new
       one.

For people comfortable with a terminal
--------------------------------------

``python tools/proxy_check.py --base <proxy address> --origin <your origin>``
runs the same checks as Part 4 and names what to fix. :doc:`endpoints`,
:doc:`nebius` and :doc:`offline` cover every option in detail.
