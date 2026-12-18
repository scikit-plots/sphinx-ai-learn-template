# Makefile — shortcuts for macOS/Linux. Windows: use the commands in README.md
# (or `nox`), they are the same commands without make.
#
#   make install   create .venv and install requirements/dev.txt (idempotent)
#   make html      strict build -> docs/_build/html (warnings are errors)
#   make live      serve http://127.0.0.1:8000 and rebuild on save
#   make test      run the test suite
#   make check     everything CI checks: vendor lock, content, lint, tests, build
#   make clean     remove build output and generated RST (never JSON)
#   make proxy-check  call the configured AI proxy as a browser would (ORIGIN=... for CORS)

PYTHON ?= python3
VENV   ?= .venv
BIN    := $(VENV)/bin
SPHINXOPTS ?=
STAMP  := $(VENV)/.installed

.DEFAULT_GOAL := help
.PHONY: help install html live test lint vendor-check content check clean proxy-check

help:
	@sed -n '3,11p' Makefile

$(STAMP): requirements/docs.txt requirements/dev.txt requirements/themes.txt
	$(PYTHON) -m venv $(VENV)
	$(BIN)/python -m pip install --upgrade pip
	$(BIN)/python -m pip install -r requirements/dev.txt
	@touch $(STAMP)

install: $(STAMP)

html: $(STAMP)
	$(BIN)/python -m sphinx -b html -W --keep-going -j auto docs docs/_build/html $(SPHINXOPTS)
	@echo "Open docs/_build/html/index.html"

live: $(STAMP)
	$(BIN)/sphinx-autobuild docs docs/_build/live --host 127.0.0.1 --port 8000 \
		--watch site.toml --watch vendor \
		--ignore "*/learn-ai/*.rst" --ignore "*/_build/*" --ignore "*.pyc"

test: $(STAMP)
	$(BIN)/python -m pytest

lint: $(STAMP)
	$(BIN)/ruff check tools tests docs/conf.py docs/_ext noxfile.py
	$(BIN)/ruff format --check tools tests docs/conf.py docs/_ext noxfile.py

vendor-check:
	$(PYTHON) tools/sphinx_ext_vendor.py check

content: $(STAMP)
	$(BIN)/python tools/learn_content.py validate
	$(BIN)/python tools/learn_content.py materialize --check

check: vendor-check content lint test html

# Not part of `check`: it needs the proxy reachable, and CI may not be.
proxy-check:
	$(PYTHON) tools/proxy_check.py $(if $(ORIGIN),--origin $(ORIGIN))

clean:
	rm -rf docs/_build
	@if [ -x $(BIN)/python ]; then $(BIN)/python tools/learn_content.py clean; fi
