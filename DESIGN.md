# DESIGN — sphinx-ai-learn-template

Read this before changing anything. It states what the template guarantees,
why each decision was made, what was measured, and what is still wrong upstream.

## 1. Goal and non-goals

**Goal.** Anyone, from a first-time Sphinx user to a maintainer, can clone this
repository and build a working AI Learn site in minutes, without installing
scikit-plots, and the site stays correct as upstream evolves.

**Non-goals.** No fork of the extension (upstream owns it; this repository only
selects, pins and verifies it). No AI calls at build time. No network at build
time. No second content format: canonical JSON stays the only authoring source.

## 2. Big picture

```
 site.toml ──► docs/conf.py ──► learn_site.resolve_stack ──► _sphinx_ext (vendored | installed | path)
    │                                     │                         │
    │                       API handshake (STACK_API == 1)          ▼
    │                                                   _sphinx_ai_learn.setup()
    ▼                                                               │ config-inited
 preflight (members, theme, schema)   docs/learn-ai/**.json ──► validate ──► materialize RST (write-if-changed)
                                                                    │
                                                             Sphinx read/write (parallel safe)
                                                                    │
                                          HTML + build-manifest.json (versions, locked commit, content revision)

 Authoring:  CLI / browser studio ─► publication (revision-bound) ─► publication_plan ─► JSON diff ─► review ─► merge
 Upstream:   pyproject [tool.sphinx-ext-vendor] ─► scan (AST) ─► closure ─► sync ─► lock ─► check (CI)
```

### Invariants (each is enforced by code and covered by a test)

| # | Invariant | Enforced by |
|---|---|---|
| I1 | Vendored bytes == lock, always | `sphinx_ext_vendor.py check` in CI; build warning under `-W` |
| I2 | The closure is complete: no vendored unit imports an absent unit unconditionally | `plan_closure` raises |
| I3 | Every upstream conditional dependency is an explicit decision | `undeclared conditional dependencies` error |
| I4 | Same inputs → same bytes (vendoring, lock, RST, HTML) | idempotency tests; `-j1` == `-j4` test |
| I5 | JSON is the only authoring source; RST is derived and git-ignored | `.gitignore`; `clean` deletes only marker-owned RST |
| I6 | Content writes go through upstream `publication_plan`, revision-bound | `learn_content.py`; stale-publication test |
| I7 | One process, one stack root | upstream `check_namespace`; `resolve_stack` refuses a second `_sphinx_ext` |
| I8 | Declared dependency floors are tested floors | `constraints-min.txt` CI leg |
| I9 | Misconfiguration fails before the build with the fix in the message | `site.toml` schema, member, theme, media checks |
| I10 | Every profile vendors, installs and builds strictly as documented | `requirements/<profile>.txt` == `FEATURE_REQUIREMENTS`, floors pinned in `constraints-min.txt`; a network test per profile re-vendors and builds |
| I11 | No credential enters the build: `[endpoint]` holds a public proxy URL; credential-named settings, credential- or query-bearing URLs, an endpoint with `runtime = "none"`, and `runtime = "endpoint"` without one are refused, without echoing the value | `learn_site._endpoint`; build tests (endpoint runtime offline, assistant runtime with network) put provider keys in the environment and find them in no output file |

### Failure modes and their handling

| Failure | Detection | Result |
|---|---|---|
| Hand-edited vendored file | lock hash mismatch | CI `check` exit 2; strict build fails |
| Upstream adds an optional member | AST scan finds an undeclared conditional edge | `sync`/`plan` refuse; maintainer decides |
| Upstream breaks the cross-extension API | `SPHINX_EXT_STACK_API` != 1 | build stops, names the fix |
| `main` moves | lock pins the resolved commit | rebuilds reuse the commit until `--upgrade` |
| Media disabled but content embeds YouTube | catalogue check after materialization | one clear error instead of N "Unknown directive" errors |
| Windows checkout rewrites line endings | `.gitattributes` `-text` on vendor, lock, JSON | hashes stay valid |
| Stale publication file | upstream `base_revision` check | refused, nothing written |
| Theme missing | `find_spec` before Sphinx starts | install hint |
| Profile packages missing | `find_spec` before Sphinx starts (`check_requirements`) | names `requirements/<profile>.txt` |
| Temp dir reached through a symlink (macOS: `/var` -> `/private/var`) | the extension refuses a content root with a symlinked ancestor | `learn_content.py` stages under the resolved temp root (F12) |

## 3. Decisions

**D1 — Vendor a computed closure, not the whole stack and not the whole package.**
Alternatives measured: installing scikit-plots (heavy, compiled, and what
`scikit-plots/learn` does today, F1); vendoring the whole 854-file stack (13 MB
assistant tier included, shadows the real `scikitplot` package, F1); git
submodule (pulls the whole repository, no subset, no integrity record);
`scikit-plots-sphinx-ext` wheel (supported here as `installed`, but incomplete
on its own, F5, and its index was unreachable from this build sandbox). The
minimal closure is 5 units, 111 files, about 1 MB.

**D2 — Closure by static analysis, decisions in config, results in a lock.**
`tools/sphinx_ext_vendor.py` parses every module (no upstream code runs) and
resolves relative imports, absolute `_sphinx_ext` imports, and
`setup_extension`/`import_module` calls with literal or `root + "._member"`
arguments. Edges under `if`/`else` or `try/except ImportError` are conditional;
`TYPE_CHECKING` imports are ignored. Config (`pyproject.toml`) says *what*;
the lock (`sphinx-ext.lock.json`, sorted JSON, no timestamps) says *which
bytes from which commit*. This mirrors pip-tools/uv: intent vs resolution.
Over-inclusion is the only possible static error, and it is safe; the docs
build in a clean environment is the empirical check.

**D3 — One customization surface.** `site.toml` holds everything a site
owner changes; `conf.py` only reads it. Unknown keys fail. This keeps
template upgrades mergeable and lets Copier render exactly one file.

**D4 — Plain runnable repo that is also a Copier template.** GitHub "Use this
template" needs no tools. `copier copy` asks six questions; `copier update`
merges later template improvements. Copier renders `site.toml.copier` and skips
its verbatim sibling `site.toml`; CI proves the default render equals the
committed file. No tasks or hooks, so `--trust` is never needed.

**D5 — Reuse upstream authorities instead of re-implementing them.** Record
creation, citation and publication replay call `publication_plan`; cleaning
uses the public `GENERATED_MARKER`; the seed content was created through two
publication files that a test replays byte for byte.

**D6 — Fail closed, early, with the fix in the message.** See §2 failure modes.

## 4. Dependency policy

* Requirement files declare ranges, never `==`. Every floor is the oldest
  version CI installs (`requirements/constraints-min.txt`, a test fixture, not a
  declaration). No upper caps: the weekly CI run tests new releases; a cap needs
  a linked issue.
* Direct imports are declared even when transitive (`docutils`, `jinja2`,
  `requests`, `pyyaml`).
* Floors are justified by evidence, not habit:
  * `sphinx>=7.3`: the extension writes `:no-search:`; on 7.2.6, 36 search terms
    pointed at fragment pages; on 7.3.7, zero (F4).
  * `jinja2>=3.1.6`: security floor (CVE-2025-27516).
  * `pyyaml` in the media profile: F6.
  * `markdownify>=1.0` in the assistant profile: on Sphinx 7.3.7, 0.11.6 and
    0.14.1 wrote different Markdown for all 122 pages (0.11.6 leaked page
    metadata into it); 1.0.0 matched 1.2.4 on every page apart from whitespace (F10).
    `beautifulsoup4>=4.9`: 4.9.3 gave the same 122 pages as 4.15.0.
* Python 3.10–3.13 tested. Note: Sphinx 9.1 needs Python ≥ 3.12 and 9.2 needs
  ≥ 3.13, so older Pythons resolve older Sphinx automatically.

## 5. Security model

* A docs build executes code (`conf.py`, extensions). CI jobs get read-only
  tokens, no secrets and `persist-credentials: false`; Actions are pinned by
  commit SHA; only the re-vendor job may write, and it opens a PR, never merges.
* The vendoring tool never executes upstream code, rejects symlinks and
  non-regular files, bounds file and total size, validates every path, and runs
  git without a shell with `GIT_TERMINAL_PROMPT=0`.
* The content tool writes only `.json` paths proven to stay inside the content
  root, atomically.
* Defaults are safe: `runtime = "none"` (no AI calls from pages), no media
  embeds, no theme options that make readers' browsers call third parties.
* `build-manifest.json` holds versions and digests, never paths, environment
  variables or secrets.
* AI requests go from the reader's browser to a proxy the site owner runs; the
  provider keys are that proxy's secrets. The build reads one AI value, the
  proxy's public base URL (`[endpoint] base` / `AI_PROXY_BASE`), so a key in a
  Read the Docs or CI environment still reaches no page (I11).

## 6. Scale and performance (measured)

| Content | Build | Notes |
|---|---|---|
| Seed: 119 JSON files | ~5 s strict build, 128 HTML pages | incremental rebuild: 0 RST changed |
| Real `learn` tree: 677 JSON files | builds with only the minimal closure | ~117 MB HTML; a topic page is ~450 KB |

`-j auto` is safe (the extension declares parallel safety; the test suite checks
`-j1` and `-j4` output are byte-identical). Live preview ignores generated RST,
so one JSON edit causes exactly one rebuild (measured). Page weight on large
trees is an upstream concern (each topic page embeds its full section set).

## 7. Verification evidence (this release)

| Check | Result |
|---|---|
| Test suite, newest deps (Py 3.13, Sphinx 9.2.0) | 65 passed, 2 network skipped |
| Test suite, floors (Py 3.10, Sphinx 7.3.7, docutils 0.20.1, sphinx-design 0.5.0, PyData 0.15.4) | 65 passed |
| Network tests: remote sparse fetch → same `tree_digest`; media profile build | 2 passed |
| Stack sources: vendored, installed (`scikit-plots-sphinx-ext` built from the same commit), path | all strict builds pass |
| Themes: PyData, Furo, Alabaster | strict builds pass |
| Copier: default render == committed `site.toml`; custom answers with quotes → valid TOML, strict build | pass |
| `sync` twice | second run writes 0 files, lock unchanged |
| Ruff lint + format, doctests | clean |

## 8. Findings upstream (with evidence and fixes)

Paths are relative to `scikitplot/_externals/_sphinx_ext/` at commit
`df6f7929fcf2f9959fb37f4aa622b181051edac5`, unless they name another repository.

| # | Severity | Finding | Evidence | Fix proposed |
|---|---|---|---|---|
| F1 | High | `scikit-plots/learn` builds are not reproducible: RTD curls `requirements/doc.txt` from mutable `main`, edits it with `sed`, adds unpinned packages, pip-installs the whole scikit-plots package, **and** vendors an 854-file copy of the stack under `docs/source/scikitplot/` whose empty `__init__.py` shadows the installed package via `sys.path.insert(0, ".")` | `learn/.readthedocs.yaml`; `learn/docs/source/conf.py`; `learn/docs/source/scikitplot/__init__.py` (0 bytes) | Adopt this template's model: closure + lock + docs-only requirements |
| F2 | Medium | `ai_learn_media = False` only skips loading the media extensions; the materializer still writes `.. youtube::` for videos with `media.youtube_id`, so the build fails with "Unknown directive type" per record | `_sphinx_ai_learn/_materialize.py:569` (`_media_directive`), `_sphinx.py:496`, `_pages.py` (video cards) | Validate at `config-inited` and raise one `ConfigError` (template does this in `learn_site.py`) |
| F3 | Medium | Card headers use the legacy `^^^` separator, deprecated in sphinx-design 0.8 (`design.card_legacy`), so `-W` builds fail on current sphinx-design | `_sphinx_ai_learn/_materialize.py:553` | Emit `card-header` and require `sphinx-design>=0.8`, or keep `^^^` and document the suppression. Template suppresses exactly this subtype |
| F4 | Low | `:no-search:` is honoured from Sphinx 7.3; upstream declares `sphinx>=5.0.0`, so older Sphinx indexes fragment pages (measured: 36 terms on 7.2.6) | `_sphinx_ai_learn/_materialize.py:1961, 2131`; `requirements/doc.txt` | Emit `:nosearch:` (still read by Sphinx 9: `builders/html/__init__.py:1017`) or raise the floor to 7.3 |
| F5 | Medium | `scikit-plots-sphinx-ext` cannot run `_sphinx_ai_learn` by itself: `sphinx_design` is loaded unconditionally but appears only in the `collection`/`gallery-grid` extras; there is no `ai-learn` extra | `libs/sphinx-ext/pyproject.toml:62-82`; `_sphinx_ai_learn/_sphinx.py:481` | Add `ai-learn = ["sphinx-design"]` |
| F6 | Medium | The `gallery-grid` extra lacks `pyyaml`, but `_sphinx_gallery_grid` imports `_sphinx_collection._yaml`, which imports `yaml` at module level | `libs/sphinx-ext/pyproject.toml:80-82`; `_sphinx_gallery_grid/directive.py:73`; `_sphinx_collection/_yaml.py:15` | Add `pyyaml` to `gallery-grid` |
| F7 | Low | Five `_sphinx_ai_learn` tests read the sibling `_sphinxcontrib_youtube` sources and fail (instead of skipping) when that optional member is absent | `_sphinx_ai_learn/tests/test___init__.py:117, 142, 178` | Move them to the youtube suite or `pytest.skip` when absent |
| F8 | Low | The stack-root `conftest.py` imports the outer `scikitplot.logging`, so the standalone `_sphinx_ext` root that the README documents cannot load it | `conftest.py:44` | Guard the import or move the fixture |
| F9 | Info | Drafts cannot set `related`, and the real catalogue's relation graph is fully connected (every topic reaches 42 of 50 subjects), so no subset of the real tree can be copied without rewriting relations | `_sphinx_ai_learn/_publication.py` (`record_from_draft`) | Consider an `update-relations` publication operation |
| F10 | Medium | The `ai-assistant` extra declares `markdownify` with no floor, and the assistant profile also needs `_sphinx_feedback` declared: its proxy imports it conditionally. Without `bs4` and `markdownify` the assistant warns (no `page.md`, no `llms.txt`), so `-W` builds fail; 0.x `markdownify` writes different Markdown | `libs/sphinx-ext/pyproject.toml` (`ai-assistant`); `_sphinx_ai_assistant/__init__.py` (`MarkdownConverter` import); `_sphinx_ai_assistant/_hf_spaces_proxy/app.py` (feedback imports) | Not upstream: the distribution's extras deliberately name packages without ranges (`libs/_tools/tests/test_registry.py` rejects a `>`), leaving ranges to the project that enables an extension. The floor therefore lives here, in `requirements/assistant.txt`; the template also excludes `_sphinx_feedback` |
| F11 | Low | With `ai_assistant_panel_api_models = []` (the default), the build never adds the stub models although `ai_assistant_panel_stub_models` is on and `ai_assistant_panel_api_url` is set: an empty list is falsy, so the value is re-read as a string (`None`) and the injection skips it. The browser adds them at run time from `panelApiUrl`, so readers still see them | `_sphinx_ai_assistant/__init__.py` (`_panel_models_raw = _cfg_list(...) or _cfg_str(...)`, `_with_stub_models`) | Choose the reader by the value's type, not its truthiness (proposed upstream: scikit-plots PR #1185) |
| F12 | Medium | `publication_plan` fails on macOS with "content root may not be a symlink": `_validate_projected_tree` stages the proposed tree under `tempfile.TemporaryDirectory()`, whose default root `/var/folders/...` has a symlinked ancestor, and `load_content_tree` refuses any symlinked ancestor. Every `new`, `cite` and `apply` fails there | `_sphinx_ai_learn/_publication.py` (`_validate_projected_tree`); `_sphinx_ai_learn/_materialize.py` (`load_content_tree`) | Stage under `Path(directory).resolve()`. The template sets `tempfile.tempdir` to the resolved root for each command |

## 9. How I would run this process (capabilities, skills, logic, flow)

The template is the product of a repeatable process; the same process applies
to any "make subsystem X usable on its own" request.

**Flow**

1. **Frame** — write goal, non-goals, inputs, outputs, invariants and failure
   modes first (§1–2), plus measurable acceptance criteria (`tasks/todo.md`).
2. **Observe reality** — read the real code and the real consumers (both
   repositories), run the real build, and keep every finding with file:line.
3. **Derive, do not guess** — compute the dependency closure statically, then
   confirm it empirically (clean-environment build, upstream tests on the subset).
4. **Decide explicitly** — record each choice with rejected alternatives (§3).
   Anything optional upstream becomes a declared decision, enforced by a gate.
5. **Build the smallest complete thing** — one config file, one lock, two tools,
   thin glue; reuse upstream authorities instead of re-implementing them.
6. **Prove it** — tests for every invariant; min and latest dependency legs;
   every theme; every stack source; idempotency and determinism; network tests
   for the remote paths.
7. **Make it self-maintaining** — CI gates, a weekly re-vendor PR, Dependabot for
   action pins, a lessons log (`tasks/lessons.md`) turned into rules.

**Capabilities a maintainer (human or agent) needs**

| Capability | Used for |
|---|---|
| Static analysis (AST) | closure, conditional edges, drift detection |
| Reproducible environments (venv/uv/nox, multiple Pythons) | min/latest legs, theme matrix |
| Git plumbing (sparse, partial, shallow fetch) | fetching a 22 MB subset instead of the whole repository |
| Hashing and canonical serialisation | locks, determinism proofs |
| Sphinx internals (events, priorities, config, parallel safety) | preflight ordering, manifest, strict builds |
| Packaging (PEP 621, extras, partial distributions) | the `installed` source and F5/F6 |
| Templating (Copier sibling rule, escaping) | generation and updates |
| Supply-chain hygiene | SHA-pinned actions, no secrets in docs builds |

**Skills worth packaging for reuse**: "vendor a subset of a package with a lock",
"prove a docs build deterministic", "turn a runnable repo into a Copier
template with a drift gate", "find the true minimum dependency versions".

## 10. Research memory applied

Rules from the supplied research notes that shaped this design (file: lines):
docs-only environments and no app install for docs (readthedocs-guidelines,
Read-the-Docs-Tutorial-Template 93–98, 488); explicit `build.os`, Python that
satisfies Sphinx's `Requires-Python`, `fail_on_warning`, `formats: []`
(Read-the-Docs 257–286, Tutorial-Template 20–26); ranges in metadata with
min+latest CI (Sphinx.md 518–528, sphinxcontrib-skeleton 265–276); truthful
`parallel_read_safe` checked by a `-j` diff (Sphinx.md 353–404); SHA-pinned
actions and no secrets in builds (Sphinx.md 612–640); plain runnable repo that
is also a Copier template with a render gate and no `--trust`
(sphinx-doc-template, cookiecutter research); theme as an allowlisted input with
a CI matrix (rtd-sphinx-themes-examples 483–503); build manifest per build
(rtd-sphinx-themes-examples 465–479); live preview without rebuild loops
(docsbuild-scripts 323–329); revision-bound, idempotent operations and
truthful mode labels (production-ai-agents-for-media-generation 302–335);
regenerate from pristine sources and test A→B→A (inhouse-ai 480–498, used for
profile switching tests). JupyterLite deployment rules (separate origin, pinned
kernel set, `jupyter lite check`) are recorded for the follow-up in §11.

## 11. Next steps (not in v1.0.0)

* JupyterLite companion site for notebooks (separate origin, pinned kernel set).
* Upstream fixes F2–F8; then drop the `design.card_legacy` suppression (F3).
* A models page generated from the proxy's generation catalog (upstream note
  `models-are-not-documented-on-the-site.md`).
