# Changelog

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
