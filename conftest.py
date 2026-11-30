"""Repository-root pytest configuration (docs/PLAN.md step 1).

``src/`` and ``tests/`` are prepended to ``sys.path`` once, at this module's
load time, so that pytest run from the repository root can import the
``skymodel`` package and the ``tests/oracle.py`` helper with no install step and
no ``pythonpath`` ini option; pytest imports this file before any test module.

The session fixtures below load the expensive inputs (the 9,110-line Yale BSC5
catalog, the DE421 SPK kernel) once per test session instead of once per test.
Their bodies import the modules they need lazily, so this file imports cleanly
while ``skymodel.catalog``, ``skymodel.observer`` and ``tests/oracle.py`` are
still being added by later beads.
"""

import importlib
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "src"
TESTS = ROOT / "tests"
DATA = ROOT / "data"

if str(TESTS) not in sys.path:
    sys.path.insert(0, str(TESTS))

if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

CATALOG_PATH = DATA / "bsc5.dat.gz"


@pytest.fixture(scope="session")
def catalog():
    """Return the parsed Yale BSC5 catalog as a list of StarRecord objects.

    Provided by ``src/skymodel/catalog.py`` once that bead lands; the import is
    inside the body so a session that never asks for stars pays nothing.
    """
    from skymodel import catalog as catalog_module

    return catalog_module.load_catalog(str(CATALOG_PATH))


@pytest.fixture(scope="session")
def beacon():
    """Return the BEACON observer (41.4897 N, -73.9713 E, 60 m).

    Provided by ``src/skymodel/observer.py`` once that bead lands.
    """
    from skymodel.observer import BEACON

    return BEACON


@pytest.fixture(scope="session")
def oracle():
    """Return the Skyfield oracle handle module (``tests/oracle.py``).

    The module caches the DE421 ephemeris and the Beacon topos, so the SPK
    kernel is read once per session; importing it here, rather than at
    conftest import time, keeps non-oracle tests free of Skyfield.
    """
    return importlib.import_module("oracle")
