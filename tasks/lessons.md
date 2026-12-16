# Lessons Learned

## Active Rules

### Rule 1: Dependencies — prove a floor before declaring it
- **When:** adding or lowering a minimum version.
- **Then:** build strictly with that exact version on the oldest Python, and
  check behaviour, not only exit codes (Sphinx 7.2.6 built cleanly yet indexed
  fragment pages; only the search-index check found it).
- **Verified by:** `nox -s tests-min`; floor listed in `constraints-min.txt`.
- **Added:** 2026-12-15

### Rule 2: Warnings — assert on messages, not on decorations
- **When:** a test checks Sphinx warning output.
- **Then:** match the message text; `[type.subtype]` suffixes are printed only
  from Sphinx 8 (`show_warning_types`).
- **Verified by:** the min leg runs the same assertions.
- **Added:** 2026-12-15

### Rule 3: Copier — rely on the templated-sibling rule, not on `_exclude`
- **When:** a runnable file must also be rendered by Copier.
- **Then:** keep `file` and `file.copier` side by side; never list `file` in
  `_exclude` (exclusion matches the rendered path and drops the render too).
- **Verified by:** CI `template` job diff.
- **Added:** 2026-12-15

### Rule 4: Vendored subsets are valid sources
- **When:** planning from a source that is itself a subset.
- **Then:** do not require `exclude-conditional` units to exist; a typo cannot
  hide a real edge because the edge would be undeclared.
- **Verified by:** `test_vendored_stack_rescans_to_the_same_closure`.
- **Added:** 2026-12-15

## Pattern Analysis
- Pattern: version-dependent behaviour discovered only by running the oldest leg.
- Occurrences: 2 (no-search metadata, warning type suffix).
- Root cause: assumptions carried from the newest toolchain.
