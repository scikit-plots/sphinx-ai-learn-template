# Third-party notices

## Vendored extension code — `vendor/_sphinx_ext/`

- Source: https://github.com/scikit-plots/scikit-plots, path
  `scikitplot/_externals/_sphinx_ext`, at the commit recorded in
  `sphinx-ext.lock.json` (`source.commit`).
- License: BSD 3-Clause, Copyright (c) 2024-present, The scikit-plots developers
  (upstream `LICENSE.txt`; per-component notices are kept inside the vendored
  files exactly as upstream ships them).
- Modifications: none. Every file is byte-identical to upstream, verified by
  `python tools/sphinx_ext_vendor.py check`.

## Seed content — `docs/learn-ai/`

- Structure pages, the 13 topic-prompt and 5 skill definitions, and the text of
  the two topics, two sources and one open problem come from
  https://github.com/scikit-plots/learn (BSD 3-Clause, Copyright (c) 2026,
  scikit-plots). Skill `related` lists were emptied because the related records
  are not part of the seed; records were re-created through the publication
  files in `examples/publications/`.

## Referenced documentation

- Source records point to scikit-learn 1.9 documentation pages
  (https://scikit-learn.org/1.9/); nothing from them is copied.
