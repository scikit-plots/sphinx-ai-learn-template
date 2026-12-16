# Contributing

1. `make install` (or `pip install -r requirements/dev.txt`).
2. Make the change. Content: `python tools/learn_content.py ...`; code: keep
   NumPyDoc docstrings and add a test for every new behaviour.
3. `make check` must pass: vendor lock, content determinism, ruff, tests,
   strict build. CI additionally runs the dependency floors (Python 3.10),
   Windows and macOS, every theme, and the Copier render gate.

## Rules

- **Never edit `vendor/`.** Fix upstream in scikit-plots, then re-vendor with
  `python tools/sphinx_ext_vendor.py sync --upgrade`. To develop against a local
  upstream checkout, set `SPHINX_EXT_SOURCE=/abs/path/to/_sphinx_ext`.
- **Never commit generated RST** under `docs/learn-ai`; JSON is the source.
- **Dependencies are ranges.** Raising a floor means editing
  `requirements/*.txt` and `requirements/constraints-min.txt` together, with
  the reason in the commit message.
- **Changing `site.toml` keys** means changing `site.toml.copier`,
  `docs/_ext/learn_site.py`, its tests, and `CHANGELOG.md` (schema migration).
- **Source records** pass a human metadata review: confirm URL, publisher and
  version before `--metadata-reviewed`.

## AI-assisted contributions

Allowed and welcome, with the same bar as any change: disclose AI assistance in
the PR description, review every line yourself, and include the evidence (test
output, build log). Generated content is a draft until a person has checked it
against its cited sources.
