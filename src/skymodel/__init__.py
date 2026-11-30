"""Python reference sky model for the N64 Planetarium (docs/PLAN.md step 1).

Positions of the stars, Sun, Moon and planets for a given time and place
(Beacon, NY: 41.4897 N, -73.9713 E, 60 m), used as the oracle for the C port.

``__version__`` is written into the header of the generated test vectors in
tests/vectors so the C side can tell which model produced them.

Model submodules are re-exported lazily through PEP 562 ``__getattr__`` as the
build order lands them, so ``from skymodel import timeutils`` works as soon as
src/skymodel/timeutils.py exists and never needs a stub here.
"""

import importlib

__version__ = "0.1.0"


def __getattr__(name: str) -> object:
    try:
        return importlib.import_module(f".{name}", __name__)
    except ModuleNotFoundError as exc:
        if exc.name not in {name, f"{__name__}.{name}"}:
            raise
        raise AttributeError(
            f"module {__name__!r} has no attribute {name!r}"
        ) from exc
