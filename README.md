# sphinx-ai-learn-template

A clone-and-run starting point for a source-grounded learning site built with
the scikit-plots **`_sphinx_ai_learn`** Sphinx extension: topics explained with
cited evidence, versioned sources, open problems, reusable prompts and skills.

**You do not install scikit-plots.** The five extension modules the site needs
(about 1 MB, 111 files) are vendored in `vendor/_sphinx_ext` and verified
byte for byte against `sphinx-ext.lock.json`, which pins the upstream commit.

```bash
git clone https://github.com/scikit-plots/sphinx-ai-learn-template my-site && cd my-site
python -m venv .venv && . .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements/docs.txt
python -m sphinx -b html -W --keep-going docs docs/_build/html
```

Open `docs/_build/html/index.html`. That strict build is the same one CI and
Read the Docs run.

## Pick your path

| You are… | Do this | Read |
|---|---|---|
| **New to Sphinx** | the four commands above, then `make live` for live preview on http://127.0.0.1:8000 | `docs/guide/quickstart.rst` |
| **Writing content** | `python tools/learn_content.py new topic --title "..."` → edit → `make html` | `docs/guide/authoring.rst` |
| **Starting your own site** | GitHub **Use this template**, or `copier copy gh:scikit-plots/sphinx-ai-learn-template my-site`, then edit `site.toml` | `docs/guide/customizing.rst` |
| **Adding AI (studios, chat)** | No coding: two Read the Docs variables, `AI_LEARN_RUNTIME=endpoint` and `AI_PROXY_BASE=<your proxy>`, step by step in `docs/guide/ai-step-by-step.rst`. Or `runtime` and `[endpoint]` in `site.toml`. Keys stay on the proxy | `docs/guide/ai-step-by-step.rst`, `docs/guide/endpoints.rst` |
| **Maintaining / extending** | `nox -l`; `tools/sphinx_ext_vendor.py plan|sync|check`; profiles; CI | `DESIGN.md` |

## What is where

```
site.toml                 the ONE file you edit: name, theme, site id, runtime, media and where files are kept, stack source
docs/learn-ai/**.json     canonical content (the only authoring source; RST is generated)
docs/conf.py              thin Sphinx config, every value from site.toml
docs/_ext/learn_site.py   site.toml schema, stack resolution, preflight checks, build manifest
vendor/_sphinx_ext/       vendored upstream code — never edit by hand
sphinx-ext.lock.json      upstream commit + SHA-256 of every vendored file
tools/sphinx_ext_vendor.py  scan / plan / sync / check / fetch the vendored closure
tools/learn_content.py    validate / materialize --check / new / cite / apply / clean
examples/publications/    the two reviewed publications that created the seed content
requirements/             version ranges; constraints-min.txt = the tested floors
noxfile.py, Makefile      every command, for every OS
.github/workflows/        CI (min/latest/OS/theme matrix, lock gate, Copier gate), weekly re-vendor PR
copier.yml, site.toml.copier  optional generator + `copier update` for derived sites
```

## Everyday commands

| Goal | Command |
|---|---|
| Strict build | `make html` · `nox -s docs` |
| Live preview | `make live` · `nox -s live` |
| Validate content | `python tools/learn_content.py validate` |
| Prove deterministic output | `python tools/learn_content.py materialize --check` |
| New record | `python tools/learn_content.py new topic --title "..." --summary "..."` |
| Cite a source | `python tools/learn_content.py cite --record ID --section summary --source ID --locator "..."` |
| Apply a reviewed publication | `python tools/learn_content.py apply file.json [--dry-run]` |
| Verify vendored code | `python tools/sphinx_ext_vendor.py check` |
| Update vendored code | `python tools/sphinx_ext_vendor.py sync --upgrade`, or one click: **Actions > Vendor upstream > Run workflow** (optional `ref`: a scikit-plots branch, tag or commit), which tests the result and opens a PR, or renews the open one |
| Everything CI checks | `make check` · `nox` |

## Profiles: small to large

| Profile | Vendored | Enable | Extra requirements |
|---|---|---|---|
| **minimal** (default) | `_sphinx_ai_learn`, `_sphinx_collection`, 3 modules — ~1 MB | nothing | `requirements/docs.txt` |
| **media** | + `_sphinx_gallery_grid`, `_sphinxcontrib_youtube`, `_sphinx_youtube_core` | `media = true` | `requirements/media.txt` |
| **assistant** | + `_sphinx_ai_assistant` (~13 MB) | `runtime = "assistant"` | `requirements/assistant.txt` |

The AI studios alone need no profile: `runtime = "endpoint"` plus `[endpoint]`
in `site.toml` (see "AI endpoint" below).

Change the `optional` / `exclude-conditional` lists in `pyproject.toml`, then
`python tools/sphinx_ext_vendor.py sync`. The tool computes the closure itself
and refuses to run while any upstream conditional dependency is undeclared.

## AI endpoint: a public URL here, keys on the proxy

With `runtime = "endpoint"` (the studios) or `"assistant"` (the studios plus the
chat panel), readers' browsers talk to **your** AI proxy (scikit-plots'
`_hf_spaces_proxy`, for example as a Hugging Face Space). `site.toml`
holds only its public URL; `AI_PROXY_BASE` overrides it per build (e.g. on Read
the Docs). Provider keys (Nebius, OpenAI, Hugging Face) are proxy secrets: the
build refuses credential-like settings and credential-bearing URLs. Recipes for
stub models, Read the Docs + Space + Nebius, and local work:
`docs/guide/endpoints.rst`.

## Publishing AI-generated content: draft pull requests

When a reader presses **Publish** in an AI Learn studio, the AI proxy starts this
repository's **AI Learn reviewed publication** workflow
(`.github/workflows/ai-learn-publish.yml`). It authenticates the request (its SHA-256 is
its ID), plans it with the vendored planner through `tools/learn_content.py apply`, changes
only canonical JSON under `docs/<content_root>`, checks that the tree still validates and
materializes deterministically, and opens a **draft** pull request that lists what changed in
the catalog since the draft was generated (`learn_content.py drift`). Nothing is published until
a maintainer marks the draft ready and merges it; closing it discards that request for good.
The same request always lands on the same branch, so a retry never opens a second review.

The job that runs Python has a read-only token; the job that pushes and opens the pull
request runs no repository code and accepts only a patch of `docs/<content_root>/*.json`.

Setup, once: Settings > Actions > General > "Allow GitHub Actions to create and approve pull
requests"; on the proxy, a site profile whose `learn_publication` names this repository
(the target `github-template-ai`, with `repository` set for a clone), and a dispatch
credential with Actions read/write here. Check the connection with **Run workflow**,
operation `test` (no checkout, no branch). Locally, the same steps:
`python tools/learn_content.py apply request.json --request-id <sha256>`.

## Backup of what readers answer

Approved ratings and page feedback are files of this repository. The workflow **Feedback backup** copies them to
`<owner>/<repository>-feedback-backup`, on GitHub or another platform. It is off until you set a key, and every name
follows from your repository. Setup in five steps: `docs/guide/feedback-backup.rst`.

## Where the extension code comes from

| `[stack] source` / `SPHINX_EXT_SOURCE` | Use it when |
|---|---|
| `vendored` (default) | always, unless you have a reason not to: offline, pinned, minimal |
| `installed` | you prefer packages: `pip install scikit-plots-skinny scikit-plots-sphinx-ext` (nightly index: `https://pypi.anaconda.org/scikit-plots-wheels-staging-nightly/simple`) plus `requirements/docs.txt` |
| `/abs/path/to/scikitplot/_externals/_sphinx_ext` | you are developing the extension itself |

### Keeping the vendored code current

`vendor/` follows [scikit-plots](https://github.com/scikit-plots/scikit-plots) together with
[learn](https://github.com/scikit-plots/learn) and the AI proxy Space
[scikit-plots/ai](https://huggingface.co/spaces/scikit-plots/ai). In scikit-plots, the workflow
**CD 📚 Docs stack** shows which scikit-plots commit each of them runs (`status`), starts this
repository's **Vendor upstream** at a chosen commit (`propose`), and deploys the Space once
this repository and learn are current (`deploy`). From a scikit-plots checkout, the same table:
`python tools/maint_tools/docs_stack_status.py`. Update-day steps and troubleshooting:
[the docs stack guide](https://github.com/scikit-plots/scikit-plots/blob/main/maintenances/_externals/_sphinx_ext/_sphinx_ai_assistant/_hf_spaces_proxy/README.md#the-docs-stack-update-deploy-track).

A clone of this template runs **Vendor upstream** the same way (weekly, or by hand); it never
needs the scikit-plots workflows.

## Supported versions (tested, not assumed)

| | Oldest (CI `tests-min`) | Newest (CI `tests`) |
|---|---|---|
| Python | 3.10 | 3.13 |
| Sphinx | 7.3.7 | 9.2.0 |
| docutils | 0.20.1 | 0.23.1 |
| sphinx-design | 0.5.0 | 0.8.0 |
| pydata-sphinx-theme | 0.15.4 | 0.25.0 |

Themes: PyData (default), Furo, Alabaster, all strict-built in CI.

## Troubleshooting

Every misconfiguration stops the build with the fix in the message; the full
table is in `docs/guide/troubleshooting.rst`.

## License

BSD-3-Clause (`LICENSE`). Vendored code and seed content come from scikit-plots
under BSD-3-Clause; see `THIRD_PARTY_NOTICES.md`.
