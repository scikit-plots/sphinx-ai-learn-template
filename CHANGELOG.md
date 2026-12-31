# Changelog

## Unreleased

- **A site names the search pages where its readers can look further**: the new, optional table `[look_further]` in
  `site.toml`, a name and an address for each. The links stand below a draft and on the page of each topic, source and open
  problem. Without the table there are only links to pages of the site itself, and an existing `site.toml` needs no edit. A
  site made from this template takes the new `docs/conf.py` and `docs/_ext/learn_site.py` with `copier update`.
- **One page for all media**, `learn-ai/media/index.html`, like the page of the topic prompts: what there is of each medium,
  its list, its form, and a switch for its section on the pages of topics. The first page and the menu show it in place of
  the four lists. Their addresses stay as they are, and they stand below the new page. A site made from this template adds
  `docs/learn-ai/media/index.json` and names `media/index` in `docs/learn-ai/index.json`; without them it builds as before.
- **Pictures, recordings, films and documents have a place.** The extension's `_media_cli add` stored a file and wrote its
  record, and then the build stopped, because no setting of the template said where files are kept. The places now follow
  from `repository_url` (`lab/course` keeps pictures in `lab/course-image`), and the new, optional table `[media_store]`
  in `site.toml` names others, such as a folder of the site. A site without stored files builds as before, and an existing
  `site.toml` needs no edit.
- **`docs/conf.py` no longer sets `ai_learn_explorer_search_variant`**: the extension does not read it any more, so it did
  nothing. A site made from this template removes the same line. The next extensions warn about it
  (scikit-plots#1531), and the strict build stops at a warning.
- **Vendor upstream** keeps one pull request: a new run renews the open one, on the newest default branch. Before, each
  scikit-plots commit got its own, and two that were open together conflicted in `sphinx-ext.lock.json` once one was
  merged. Add no commits to that pull request: the next run replaces its branch.
- **A backup of what readers answer**: the workflow **Feedback backup** copies approved ratings and page feedback to
  `<owner>/<repository>-feedback-backup`, on GitHub, Hugging Face, GitLab, Bitbucket or Codeberg. It runs by hand, and
  every night once `FEEDBACK_BACKUP_NIGHTLY` is `true`. A clone needs no edit; the guide has a page for the setup.
- **`[ai_learn] youtube_subscribe_url` is gone from `site.toml`**, and with it the "Subscribe"
  button: the extension no longer has either (scikit-plots#1382), so the key did nothing. A
  site that has the key removes the line; the build stops and names it otherwise.
- A publication's draft pull request says what changed in the catalog since the draft was
  generated (records and sections added, changed or deleted, from git history), so the
  reviewer can check the draft against it. New `learn_content.py drift --base-revision`;
  outside a git checkout it says so instead of guessing, and the workflow never blocks a
  publication on it.
- AI Learn publications open **draft** pull requests in this repository: the new workflow
  **AI Learn reviewed publication** authenticates the proxy's request, plans it through
  `tools/learn_content.py`, changes only canonical JSON under `docs/<content_root>`, proves
  deterministic materialization and opens a draft (never merged automatically). The job that
  runs Python is read-only; the job that pushes runs no repository code and accepts only a
  canonical-JSON patch. `learn_content.py apply --request-id` refuses bytes whose SHA-256
  differs, and `learn_content.py root` prints the content root for scripts. Tests run the
  workflow's own steps against a local remote.
- The README says how `vendor/` stays current with scikit-plots, learn and the AI proxy Space
  (the **CD 📚 Docs stack** workflow in scikit-plots and `docs_stack_status.py`), and the
  troubleshooting page covers the **Vendor upstream** workflow's three common stops.
- The `Vendor upstream` workflow takes an optional `ref` when run by hand: a scikit-plots
  branch, tag or commit to vendor exactly that (for example the commit of a coordinated
  cutover). Empty keeps the old behaviour, following `[tool.sphinx-ext-vendor].ref`. The ref
  reaches the shell only through the environment and must look like a git name; the pinned
  source is a sparse checkout outside the workspace, so nothing of it is linted, tested or
  committed.
- Vendored stack locked to scikit-plots 787ef663, which brings: the studios' context tabs
  show what is required, missing or ready (scikit-plots#1230); the Advanced options summary
  shows its chevron again (#1229); toctree entries may be external `https` links (#1221);
  relative-path checks refuse Windows roots and drives (#1222). 10 of the 115 vendored
  files change; none is added or removed.
- Vendored stack locked to scikit-plots 877e2502: the studios' model picker enables when
  the proxy's models arrive, so they can be chosen. Before, with `runtime = "endpoint"`,
  both picker buttons stayed disabled, because the picker decided at page load (before
  the proxy answered) that there was nothing to choose. Without a Model Configuration
  dialog, the main button now opens the model menu.
- The beginner and Nebius guides open real models from the Space's status page
  (sign in under Owner, click 15-60 minutes, read the risk-coloured settings) instead of
  a command; `curl` stays as the fallback for older proxies.
- Vendored stack locked to scikit-plots 8d9e843d: with `runtime = "endpoint"` and
  `models = []`, the studios list the proxy's live models (the runtime read the catalog
  from the wrong place in the proxy's status document, so only stub models showed).
- `tools/proxy_check.py` reports the proxy's billed-access policy (row `access`:
  standby, daily cap, Origin rule). The guides document the owner window
  (`PROXY_ADMIN_TOKEN`, `PAID_ACCESS_MODE`), the daily cap and cheap-model lists, with
  the matching troubleshooting rows.
- `AI_LEARN_RUNTIME` overrides `[ai_learn] runtime` for one build (validated like the
  file), so a Read the Docs project turns the AI on with two variables and no file edit;
  `site.toml` keeps `runtime = "none"` for every clone.
- New beginner guide `docs/guide/ai-step-by-step.rst`: publish on Read the Docs, create
  the proxy Space by upload, connect with two variables, check, add Nebius, and a
  symptom-to-fix table. No coding or prior Hugging Face experience assumed.
- The endpoints guide says what each setup needs (no AI, Read the Docs with an existing
  proxy, your own proxy, studios plus chat panel); the Nebius guide checks the proxy with
  `tools/proxy_check.py` before the site and lists what to do when a check fails.
- Vendored stack locked to scikit-plots b928f207. The endpoints and offline guides
  document the proxy's `compatible` image adapter, including the
  `PROVIDER_ARTIFACT_IMAGE_ALLOW_PRIVATE` opt-in for local and intranet image servers.
- `tools/proxy_check.py` (`make proxy-check`): calls the configured AI proxy as a
  reader's browser would and reports the URL, `/health`, each studio's state, whether
  every `models` id is routed, and CORS for `--origin`. Standard library only; no
  redirects followed; no key needed.
- An offline, local and intranet guide (`docs/guide/offline.rst`): build from a
  wheelhouse with no network, read the HTML from disk, run the proxy on
  `127.0.0.1` with stub models or a local model server, put a proxy on an intranet
  behind https, and the Read the Docs settings, with a checklist.
- A Nebius Token Factory guide page (`docs/guide/nebius.rst`): what it can and
  cannot generate, four steps for users, how the proxy routes and refreshes the
  live model list for developers, a pre-publish checklist, and links to the
  provider's documentation.
- Endpoints guide: the Nebius recipe now sets `BACKEND_URL` to the chat route
  (`.../v1/chat/completions`); the proxy posts to that exact URL, so the API base it
  named before failed every request. A test checks every documented `BACKEND_URL`.
- A "Models and endpoints" guide page (`docs/guide/models.rst`, the upstream
  `ai-learn-models` directive): this site's runtime, proxy, models and stub setting
  from `site.toml`, plus the proxy's live generation catalog in the browser. The
  vendored stack moves to scikit-plots `4da7d6e6`.
- `runtime = "endpoint"`: the AI studios talk to your proxy without the assistant
  panel and with nothing extra to vendor or install; `[endpoint]` maps onto the
  extension's `ai_learn_endpoint`. The vendored stack moves to scikit-plots
  `366677d9` (endpoint runtime, publication staging fix). A stack without the
  runtime stops the build with `sync --upgrade` in the message.
- `[endpoint]` in `site.toml` (`base`, `models`, `stub_models`) points the assistant
  runtime at your AI proxy; `AI_PROXY_BASE` overrides `base` for one build. Only the
  public URL enters the build: credential-named settings, credential- or query-bearing
  URLs, and an endpoint with `runtime = "none"` stop the build. New guide:
  `docs/guide/endpoints.rst` (stub models, Read the Docs + Space + Nebius, local work).
- `tools/learn_content.py` works on macOS: `materialize --check`, `new`, `cite` and
  `apply` stage a copy under the temp directory, which macOS keeps below the `/var`
  symlink, and the extension refuses a symlinked ancestor. The tool now stages under
  the resolved temp root (DESIGN.md F12).
- The assistant profile vendors and builds as documented: `requirements/assistant.txt`
  (`beautifulsoup4>=4.9`, `markdownify>=1.0`, floors tested on Python 3.10), and
  `_sphinx_feedback` (reached only from the assistant's deployable proxy) is listed in
  `exclude-conditional`. A missing profile package now stops the build with the
  requirements file to install.

## 1.0.0 — 2026-12-15

First release.

- Vendored minimal closure of `_sphinx_ai_learn` (5 units, 111 files) at
  scikit-plots `df6f7929`, with `sphinx-ext.lock.json` (per-file SHA-256).
- `tools/sphinx_ext_vendor.py`: scan, plan, sync, check, fetch; profiles via
  `optional` / `exclude-conditional`.
- `tools/learn_content.py`: validate, materialize `--check`, new, cite, apply, clean.
- `site.toml` schema 1; stack sources vendored / installed / path; preflight checks;
  `build-manifest.json`.
- Seed content (2 topics, 2 sources, 1 open problem, 13 topic prompts, 5 skills)
  created through `examples/publications/`.
- CI: min (Py 3.10 + floors) / 3.11 / 3.12 / latest (3.13) / Windows / macOS,
  theme matrix, lock gate, Copier gate, weekly links; weekly re-vendor PR.
