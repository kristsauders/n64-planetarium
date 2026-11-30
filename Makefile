# Quality gates for n64-planetarium. Run from the repository root.
#
#   make lint          python3 -m ruff check src tools tests
#   make typecheck     compileall over every Python file, plus the annotation gate
#   make vectors       regenerate the reference vectors in tests/vectors/
#   make vectors-check regenerate them into a scratch copy and fail on any drift
#   make test          lint, then vectors-check, then python3 -m pytest -q tests
#   make clean         delete caches and build output; never touches tests/vectors/
#
# No target reaches the network: nothing here runs pip install, a skyfield data
# download or any other fetch. Every input is either committed in the repo
# (src/, tools/, tests/, data/) or produced by another target in this file.
#
# ruff is used as a Python module (`python3 -m ruff`) because no ruff
# console-script is guaranteed to be on PATH. Every ruff-using gate first probes
# that $(PYTHON) can actually import ruff: if it cannot, the gate stops with an
# explanatory message instead of reporting a vacuous success.
#
# make typecheck is the static gate that is available offline on this machine:
# no mypy/pyright/pytype is installed and installing one is not allowed. It
# checks what can be checked here -- that every Python file in the repository
# compiles, and that the src/ and tools/ APIs carry type annotations (ruff's
# flake8-annotations rules). A real type checker replaces this target when one
# becomes available; nothing else about the gates changes.
#
# The target names below are frozen: the console (C) side of the build appends a
# test-c target to `test` rather than restructuring these, so keep `lint`,
# `vectors`, `vectors-check`, `test` and `clean` as they are.
#
# ROM builds get their own Makefile in a later build-order step; this file only
# covers the host-side gates that must pass before console work starts.

PYTHON ?= python3

LINT_PATHS := src tools tests
COMPILE_PATHS := src tools tests conftest.py
ANNOTATED_PATHS := src tools

VECTOR_GENERATOR := tools/generate_vectors.py
VECTOR_DIR := tests/vectors

# Shared guard for every gate that shells out to ruff.
RUFF_PROBE := if ! $(PYTHON) -c "import ruff" >/dev/null 2>&1; then \
echo "gate: $(PYTHON) cannot import the ruff module, so nothing was checked." >&2; \
echo "gate: install it into that interpreter (python3 -m pip install ruff)," >&2; \
echo "gate: or point PYTHON at one that has it: make lint PYTHON=/path/to/python." >&2; \
echo "gate: these gates fail rather than passing without a checker." >&2; \
exit 2; fi

# Shared guard for the vector gates: the generator is the only thing that writes
# $(VECTOR_DIR), so a missing generator is a hard gate failure, not a pass.
VECTOR_PROBE := if [ ! -f $(VECTOR_GENERATOR) ]; then \
echo "gate: $(VECTOR_GENERATOR) does not exist, so $(VECTOR_DIR) cannot be checked." >&2; \
echo "gate: the vector gates fail rather than passing without vectors to check." >&2; \
exit 2; fi

# `test` must run lint, then the vector check, then pytest, in that order, even
# under `make -j`; .NOTPARALLEL keeps every recipe in this file serialized.
.NOTPARALLEL:

.PHONY: lint lint-python typecheck vectors vectors-check test clean

lint: lint-python

lint-python:
	@set -e; \
	$(RUFF_PROBE); \
	echo "lint: $(PYTHON) -m ruff check $(LINT_PATHS)"; \
	$(PYTHON) -m ruff check $(LINT_PATHS)

typecheck:
	@set -e; \
	$(RUFF_PROBE); \
	echo "typecheck: $(PYTHON) -m compileall -q $(COMPILE_PATHS)"; \
	$(PYTHON) -m compileall -q $(COMPILE_PATHS); \
	echo "typecheck: $(PYTHON) -m ruff check --select ANN $(ANNOTATED_PATHS)"; \
	$(PYTHON) -m ruff check --select ANN $(ANNOTATED_PATHS)

vectors:
	@set -e; \
	$(VECTOR_PROBE); \
	echo "vectors: $(PYTHON) $(VECTOR_GENERATOR)"; \
	$(PYTHON) $(VECTOR_GENERATOR)

vectors-check:
	@set -e; \
	$(VECTOR_PROBE); \
	echo "vectors-check: $(PYTHON) $(VECTOR_GENERATOR) --check"; \
	$(PYTHON) $(VECTOR_GENERATOR) --check

test: lint vectors-check
	$(PYTHON) -m pytest -q tests

clean:
	rm -rf build .pytest_cache .ruff_cache
	find . -type d -name '__pycache__' -prune -exec rm -rf '{}' +
	find . -type f -name '*.pyc' -delete
	find . -type f \( -name '*.o' -o -name '*.d' -o -name '*.z64' -o -name '*.v64' \
	-o -name '*.n64' -o -name '*.dfs' -o -name '*.elf' \) -delete
