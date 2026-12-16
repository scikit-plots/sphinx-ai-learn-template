# docs/_templates

Project template overrides. Sphinx searches this directory before the
extension's own `_templates`, so a file here with the same relative name as an
extension template (for example `learn/<name>.html`) replaces it for this site
only. Override one block with `{% extends "!<name>.html" %}` and `{{ super() }}`
rather than copying a whole template. This README is excluded from the build.
