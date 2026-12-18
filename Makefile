PYTHON ?= python3

.PHONY: help install install-dev install-bridge test test-python test-bridge
.PHONY: install-site dev-site check-site build-site test-site

help:
	@echo "KiwiBeat   make install | install-dev | test | test-python"
	@echo "Bridge     make install-bridge | test-bridge"
	@echo "Site       make install-site | dev-site | check-site | build-site | test-site"

install: install-bridge
	$(PYTHON) -m pip install -e .

install-dev: install-bridge
	$(PYTHON) -m pip install -e ".[test]"

install-bridge:
	npm --prefix bridge ci

test: test-python test-bridge

test-python:
	$(PYTHON) -m pytest tests -q

test-bridge:
	npm --prefix bridge test

install-site:
	cd site && pnpm install --frozen-lockfile

dev-site check-site build-site test-site:
	cd site && pnpm run $(@:-site=)
