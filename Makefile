# Convenience targets. Each one runs a single documented command; nothing here
# is needed by CI. Set PYTHON if your 3.11+ interpreter has another name,
# for example: make bench PYTHON=python3.12

PYTHON ?= python

.PHONY: test bench bench-check

test:
	$(PYTHON) -m unittest discover -s tests -v

bench:
	$(PYTHON) -m bench

bench-check:
	$(PYTHON) -m bench --check
