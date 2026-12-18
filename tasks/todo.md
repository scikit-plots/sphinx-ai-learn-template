# Active Tasks

## Task: the AI studios without the assistant panel (runtime = "endpoint")

### Context
- Upstream scikit-plots #1187 added `ai_learn_runtime = "endpoint"`; this wires the
  template's `[endpoint]` onto it, so a template site generates through its own proxy
  with no 13 MB assistant profile.

### Implementation Steps
- [x] `sync --upgrade` to 366677d9 (lock check: 113 files)
- [x] `_RUNTIMES` + "endpoint"; base required; runtime-none message names both runtimes
- [x] `learn_endpoint_settings`; conf.py maps it; `check_members` refuses a stack without
      `_sphinx_ai_learn/_endpoint.py`
- [x] Docs: site.toml, endpoints guide (recipes use "endpoint"), README, customizing,
      DESIGN, CHANGELOG

### Acceptance Criteria
- [x] 5 new tests fail on main and pass here; suite 108 passed (symlinked TMPDIR, network)

## Task: a site can name its AI proxy, and no key ever enters the build

### Context
- Goal: point the assistant runtime (and later a Learn-only runtime) at a proxy from
  `site.toml` or one build variable, for any host (Read the Docs, Pages, local).
- Rationale: nothing in the template could name an endpoint, so the assistant
  profile came up with its API mode off, and nothing said where keys belong.
- Invariant: keys are proxy secrets; the build reads only a public base URL (I11).

### Implementation Steps
- [x] `Endpoint` + `_endpoint`/`_proxy_base` validation; `AI_PROXY_BASE` override
- [x] Credential-named keys refused in every table; messages never echo values
- [x] `assistant_settings` -> `ai_assistant_*` (models, stub models, profile)
- [x] `docs/guide/endpoints.rst`; README, customizing, DESIGN (I11, F11), CHANGELOG
- [x] Tests: validation matrix, env override, runtime rule, settings; network test
      proves the URL reaches the pages and provider keys in the env reach no file

### Acceptance Criteria
- [x] New site-config tests fail on the previous tree (30 failed) and pass now
- [x] Strict builds pass with and without the assistant profile

### Results Review - 2026-12-18
- Found upstream: F11 (stub models skipped at build time for an empty model list).

## Task: the content tool works when the temp dir is reached through a symlink

### Context
- Symptom: CI `tests (macos py3.13)` fails on main and on every PR: six content-tool
  tests stop with "AI Learn: content root may not be a symlink".
- Root cause: the clean room and upstream's publication check stage under the temp
  dir; macOS keeps it below `/var` -> `/private/var`; upstream refuses any symlinked
  ancestor (DESIGN.md F12). Reproduced on Linux with `TMPDIR` pointing through a symlink.

### Implementation Steps
- [x] `resolved_tempdir()` around every command (restores `tempfile.tempdir`)
- [x] Regression test that builds the macOS layout on any platform

### Acceptance Criteria
- [x] The new test fails on the old tool and passes on the new one
- [x] With a symlinked `TMPDIR`, all content-tool tests pass (were 6 failed)

### Results Review - 2026-12-18
- A checkout under a symlinked path is not affected: Sphinx resolves `srcdir`
  and the tool resolves its own location (checked).

## Task: the assistant profile vendors and builds as documented

### Context
- Goal: `runtime = "assistant"` works by following the README row alone.
- Rationale: the row said "see upstream docs". Following it, `sync` refused
  (`_sphinx_ai_assistant -> _sphinx_feedback` undeclared) and, once vendored, a
  strict build failed on two warnings (no `markdownify`, so no `page.md`/`llms.txt`).
- Root cause: no test ever exercised the profile.

### Implementation Steps
- [x] `requirements/assistant.txt`; floors in `constraints-min.txt`, measured (DESIGN.md F10)
- [x] `_sphinx_feedback` in `exclude-conditional` (proxy-only edge)
- [x] `FEATURE_REQUIREMENTS` + `check_requirements` preflight (both profiles)
- [x] Contract test per profile; network test re-vendors and builds the assistant profile
- [x] README, customizing, troubleshooting, DESIGN (I10, F10), CHANGELOG

### Acceptance Criteria
- [x] The new tests fail on the old tree (3 failed) and pass on the new one
- [x] Full suite with network tests: 71 passed on Python 3.13 (latest) and on 3.10 at the floors

### Results Review - 2026-12-18
- Out of scope, next: an `[endpoint]` table so the assistant (and later the
  Learn-only runtime) can reach a proxy without any key in the build.

## Task: sphinx-ai-learn-template v1.0.0 — clone-and-run template for `_sphinx_ai_learn`

### Context
- **Goal:** a repository anyone (newbie → senior) can clone and build in minutes,
  that runs the scikit-plots `_sphinx_ai_learn` Sphinx extension **without
  installing scikit-plots**, and that stays correct as upstream evolves.
- **Rationale:** `scikit-plots/learn` today (a) curls `requirements/doc.txt` from
  the mutable `main` branch at Read the Docs build time, (b) pip-installs the whole
  `scikit-plots` package, and (c) also vendors an 854-file copy of the full stack
  under `docs/source/scikitplot/` that shadows the installed package. Builds are
  neither reproducible nor minimal (memory: `scikit-plots-learn.md` §7.2–7.3).
- **Affected systems:** this new repository only. Upstream is read, never modified;
  upstream defects are reported with evidence (DESIGN.md §8).
- **Complexity:** Complex (> 6 steps, > 4 files, novel) → plan required.

### Prerequisites
- [x] Upstream checkouts: `scikit-plots/scikit-plots@df6f792`, `scikit-plots/learn@b42198b`
- [x] Research memory digested (31 files; 5 parallel readers, cited rules)

### Implementation Steps
- [x] 1. Dependency closure of `_sphinx_ai_learn` — static AST scan + empirical build (Est 60m, Actual 75m)
- [x] 2. `tools/sphinx_ext_vendor.py` — scan/plan/sync/check/fetch, lock with per-file SHA-256 (Est 90m, Actual 80m)
- [x] 3. `docs/_ext/learn_site.py` + `docs/conf.py` + `site.toml` — one config surface, three stack sources (Est 60m, Actual 55m)
- [x] 4. Seed content built through upstream `publication_plan` (2 topics, 2 sources, 1 problem, 13 prompts, 5 skills) (Est 45m, Actual 40m)
- [x] 5. `tools/learn_content.py` — validate / materialize --check / new / cite / apply (Est 45m, Actual 35m)
- [x] 6. Requirements (ranges + tested minimum constraints), noxfile, Makefile, Dockerfile (Est 45m)
- [x] 7. CI (min/latest/theme matrix, vendor drift gate, copier render gate), RTD config, Dependabot (Est 40m)
- [x] 8. Copier support: `copier.yml`, `site.toml.copier`, answers file; no tasks → no `--trust` (Est 30m)
- [x] 9. Tests: vendor tool, site config, content tool, docs build, preflight, seed reproducibility (Est 90m)
- [x] 10. Docs: README (3 paths), DESIGN.md (big picture + findings + process design), guide pages, CONTRIBUTING, SECURITY, CHANGELOG, NOTICE (Est 90m)
- [x] 11. Verification pass from a clean copy (Est 45m)

### Acceptance Criteria
- [x] AC1 Fresh copy → `pip install -r requirements/docs.txt` → `python -m sphinx -W` succeeds with **no scikit-plots installed**.
- [x] AC2 Same strict build passes on the tested minimum (Py 3.10, Sphinx 7.3.7, docutils 0.20.1, sphinx-design 0.5.0, pydata 0.15.4) and latest (Py 3.13, Sphinx 9.2.0, sphinx-design 0.8.0, pydata 0.25.0).
- [x] AC3 `sync` twice → second run writes 0 files; `check` detects a 1-byte edit, a missing file and an unowned file (exit 2).
- [x] AC4 Local-checkout sync and remote sparse-fetch sync produce the identical `tree_digest`.
- [x] AC5 Serial (`-j 1`) and parallel (`-j 4`) HTML output are byte-identical.
- [x] AC6 All three stack sources build: vendored, installed (`scikit-plots-sphinx-ext`), path (live checkout).
- [x] AC7 Misconfigurations fail fast with an actionable message: unknown site key, unsupported theme, media without members, YouTube video with media off, hand-edited vendor file.
- [x] AC8 Seed content is reproducible: replaying `examples/publications/*.json` on the structure reproduces `docs/learn-ai` byte for byte.
- [x] AC9 Copier render with default answers reproduces the committed `site.toml`.
- [x] AC10 Test suite green on min and latest legs; ruff clean on template-owned code.

### Risks & Mitigation
- Upstream changes a private API used by tools (`publication_plan`, `_ai_learn_catalog`) → lock pins the commit; CI conformance on upgrade PRs; preflight degrades to a no-op if private state is absent.
- New conditional dependency upstream → vendor `plan` fails until declared (explicit decision, never silent).
- Mutable upstream `main` → lock records the resolved commit; `sync` reuses it unless `--upgrade`.
- Windows CRLF checkout breaks hashes → `.gitattributes` marks `vendor/**` and the lock `-text`.
- Sphinx-design 0.8 deprecates legacy card separators emitted upstream → one narrow `suppress_warnings` entry, documented as finding F3.

### Verification Steps
- [x] Run AC1–AC10 commands; paste outputs into Results Review below.

## Results Review - 2026-12-15

### Implementation Summary
- Files: 280 tracked (111 vendored upstream, 119 canonical JSON, 50 template-owned).
- Template-owned Python: tools (2), docs/_ext (1), conf.py, noxfile, 5 test modules.

### Verification Evidence (clean committed copy, `/tmp/final`)
- [x] AC1 fresh venv + `requirements/docs.txt` only; `import scikitplot` -> ModuleNotFoundError; strict build 6.0 s, exit 0; `git status` clean afterwards.
- [x] AC2/AC10 `nox -s tests` (Py 3.13, Sphinx 9.2.0): 65 passed, 2 network skipped; `nox -s tests-min` (Py 3.10 floors): 65 passed; `nox -s lint`: all checks passed.
- [x] AC3 `test_sync_is_idempotent...`, `test_check_detects_modified_missing_unowned_and_tampered_lock`.
- [x] AC4 `RUN_NETWORK_TESTS=1`: remote sparse fetch -> identical tree_digest (2 network tests passed).
- [x] AC5 `test_serial_and_parallel_builds_are_byte_identical`.
- [x] AC6 vendored / installed (scikit-plots-sphinx-ext built from df6f792 + sphinx-design) / path: strict builds exit 0.
- [x] AC7 preflight tests in `test_docs_build.py` and `test_site_config.py`.
- [x] AC8 `test_seed_is_reproducible_by_replaying_its_publications`.
- [x] AC9 Copier default render == committed site.toml; generated project strict build OK; `copier update` to v1.0.1 merged a template change and kept a local `name` edit.
- [x] `nox -s docs-themes` (PyData, Furo, Alabaster) and `nox -s content` pass.
- [x] Live preview: one JSON edit -> exactly one rebuild (no loop).

### Deviations from Plan
- Copier `_exclude` cannot list a file that has a `.copier` sibling (lesson 3).
- Added `clean` subcommand (needed by `make clean` / `nox -s clean`).
- `exclude-conditional` units may be absent from a source (lesson 4).

### Technical Debt Created
- `suppress_warnings = ["design.card_legacy"]` until upstream F3 is fixed.
- Preflight reads the extension's private `_ai_learn_catalog` (degrades to no-op if renamed).

### Approval Checklist
- [x] Meets all acceptance criteria  - [x] Tests added  - [x] Documentation updated  - [x] Review ready
