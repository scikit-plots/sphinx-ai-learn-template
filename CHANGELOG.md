# Changelog

## Unreleased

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
