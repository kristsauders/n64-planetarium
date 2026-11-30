"""Smoke checks for the root conftest.py: sys.path wiring and session fixtures.

These tests deliberately do not touch ``sys.path`` themselves: the only reason
``skymodel`` is importable from the repository root is the entry conftest.py
inserted at its own import time.
"""

import importlib.util
import inspect
import re
import subprocess
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
TESTS = ROOT / "tests"
CONFTEST = ROOT / "conftest.py"

LAZY_MODULES = {
    "catalog": "skymodel.catalog",
    "beacon": "skymodel.observer",
    "oracle": "oracle",
}

_NOTSET = object()


def _repo_conftest():
    for module in list(sys.modules.values()):
        path = getattr(module, "__file__", None)
        if path and Path(path).resolve() == CONFTEST:
            return module
    spec = importlib.util.spec_from_file_location("repo_root_conftest", CONFTEST)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _fixture_body(name):
    """Return the fixture's own function, unwrapped from pytest's guard."""
    fixture = getattr(_repo_conftest(), name)
    wrapped = getattr(fixture, "__pytest_wrapped__", None)
    return getattr(wrapped, "obj", fixture)


def _run_python(code):
    return subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
    )


@pytest.fixture
def stub_modules():
    """Install throwaway modules so fixture bodies can run without real ones.

    The stub is put in ``sys.modules`` *and* as the parent package's attribute,
    because ``from skymodel import catalog`` prefers the attribute: once a later
    test module has imported the real submodule, the package holds it and a
    ``sys.modules`` entry alone would be walked past.  Everything installed here
    is undone on teardown, including ``sys.path`` entries, the package attribute
    and the attribute's previous value, so nothing can leak into later tests.
    """
    installed = []
    path_before = list(sys.path)

    def install(name, **attrs):
        module = types.ModuleType(name)
        for key, value in attrs.items():
            setattr(module, key, value)
        parent_name, _, child = name.rpartition(".")
        parent = sys.modules.get(parent_name) if parent_name else None
        previous_attr = getattr(parent, child, _NOTSET) if parent else _NOTSET
        if parent is not None:
            setattr(parent, child, module)
        installed.append(
            (name, module, sys.modules.get(name, _NOTSET), parent, child, previous_attr)
        )
        sys.modules[name] = module
        return module

    yield install

    for name, module, previous, parent, child, previous_attr in reversed(installed):
        if parent is not None and vars(parent).get(child) is module:
            if previous_attr is _NOTSET:
                delattr(parent, child)
            else:
                setattr(parent, child, previous_attr)
        if previous is _NOTSET:
            sys.modules.pop(name, None)
        else:
            sys.modules[name] = previous
    sys.path[:] = path_before


def test_conftest_is_autoloaded_from_repository_root():
    found = [
        module
        for module in sys.modules.values()
        if getattr(module, "__file__", None)
        and Path(module.__file__).resolve() == CONFTEST
    ]
    assert found, f"pytest did not import {CONFTEST}"


def test_conftest_prepends_src_to_sys_path():
    assert str(SRC) in sys.path
    assert str(TESTS) in sys.path


def test_skymodel_imports_without_an_install_step():
    import skymodel

    assert Path(skymodel.__file__).resolve().parent == SRC / "skymodel"
    assert skymodel.__version__


def test_conftest_import_does_not_import_the_later_model_modules():
    code = (
        "import sys\n"
        "import conftest\n"
        "src_on_path = " + repr(str(SRC)) + " in sys.path\n"
        "loaded = [name for name in "
        + repr(tuple(LAZY_MODULES.values()))
        + " if name in sys.modules]\n"
        "print('SRC=' + str(src_on_path))\n"
        "print('LOADED=' + ','.join(loaded))\n"
    )
    proc = _run_python(code)
    assert proc.returncode == 0, proc.stderr
    lines = proc.stdout.splitlines()
    assert lines[0] == "SRC=True"
    assert lines[1] == "LOADED="


@pytest.mark.parametrize("name", sorted(LAZY_MODULES))
def test_fixture_is_defined_in_root_conftest(name):
    fixture = getattr(_repo_conftest(), name)
    assert callable(fixture)
    assert getattr(fixture, "_pytestfixturefunction", None) is not None
    assert callable(_fixture_body(name))


@pytest.mark.parametrize("name", sorted(LAZY_MODULES))
def test_fixture_is_session_scoped(name):
    fixture = getattr(_repo_conftest(), name)
    assert fixture._pytestfixturefunction.scope == "session"


@pytest.mark.parametrize("name", sorted(LAZY_MODULES))
def test_fixture_body_imports_its_module_lazily(name):
    source = inspect.getsource(_fixture_body(name))
    lazy_import = re.compile(
        r"from\s+[\w.]+\s+import\b|import_module\(|^\s+import\s+[\w.]", re.MULTILINE
    )
    assert lazy_import.search(source), (
        f"fixture {name} must import {LAZY_MODULES[name]} inside its body"
    )


def test_catalog_fixture_body_loads_the_bsc5_catalog(stub_modules):
    calls = []

    def load_catalog(path=None):
        calls.append(path)
        return ["stub-record"]

    stub_modules("skymodel.catalog", load_catalog=load_catalog)
    assert _fixture_body("catalog")() == ["stub-record"]
    assert calls and str(calls[0]).endswith("bsc5.dat.gz")


def test_beacon_fixture_body_returns_the_observer_constant(stub_modules):
    sentinel = object()
    stub_modules("skymodel.observer", BEACON=sentinel)
    assert _fixture_body("beacon")() is sentinel


def test_oracle_fixture_body_returns_the_oracle_handle(stub_modules):
    module = stub_modules("oracle")
    result = _fixture_body("oracle")()
    assert result is module or getattr(result, "__module__", None) == "oracle"


def test_stub_reaches_a_submodule_an_earlier_test_already_imported(stub_modules):
    """The real submodules get imported by their own test modules in this suite.

    ``from skymodel import catalog`` resolves the package attribute before it looks
    in ``sys.modules``, so a stub that only replaced the ``sys.modules`` entry would
    start being ignored as soon as any test imports the real ``skymodel.catalog``.
    Importing it here is the point: the stub still has to win.
    """
    import skymodel.catalog  # noqa: F401 - the real module, i.e. the state to beat

    sentinel = object()
    stub_modules("skymodel.catalog", load_catalog=lambda path=None: [sentinel])
    assert _fixture_body("catalog")() == [sentinel]


def test_stub_teardown_leaves_the_real_submodules_on_the_package():
    """Run after every stub test above: ``skymodel`` must hold the real modules."""
    import skymodel
    import skymodel.catalog
    import skymodel.observer

    for child in ("catalog", "observer"):
        module = sys.modules[f"skymodel.{child}"]
        origin = getattr(module, "__file__", None)
        assert origin and Path(origin).is_file(), f"skymodel.{child} is still a stub"
        assert getattr(skymodel, child) is module


@pytest.mark.parametrize("name", sorted(LAZY_MODULES))
def test_pytest_registers_the_fixture(name):
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "--fixtures",
            "tests/test_conftest_smoke.py",
        ],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert re.search(r"^" + name + r" ", proc.stdout, re.MULTILINE), (
        f"pytest --fixtures does not list {name}"
    )


SESSION_CACHE_PROBE = '''\
import sys
import types

import pytest

catalog_stub = types.ModuleType("skymodel.catalog")


def load_catalog(path=None):
    return [path]


catalog_stub.load_catalog = load_catalog
sys.modules["skymodel.catalog"] = catalog_stub

seen = []


@pytest.fixture(scope="session", autouse=True)
def check_session_cache():
    yield
    assert len(seen) == 2, seen
    assert seen[0] is seen[1], "catalog fixture is not session-scoped"


def test_catalog_first(catalog):
    seen.append(catalog)


def test_catalog_second(catalog):
    seen.append(catalog)
'''

REEXPORT_CONFTEST = '''\
import importlib.util
import pathlib

repo_conftest_path = pathlib.Path({conftest!r})
spec = importlib.util.spec_from_file_location("repo_root_conftest", repo_conftest_path)
repo_conftest = importlib.util.module_from_spec(spec)
spec.loader.exec_module(repo_conftest)

catalog = repo_conftest.catalog
beacon = repo_conftest.beacon
oracle = repo_conftest.oracle
'''


def _run_cache_probe(tmp_path, conftest_text):
    (tmp_path / "conftest.py").write_text(conftest_text)
    (tmp_path / "test_probe.py").write_text(SESSION_CACHE_PROBE)
    return subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "test_probe.py"],
        cwd=str(tmp_path),
        capture_output=True,
        text=True,
    )


def test_session_fixtures_cache_their_values(tmp_path):
    proc = _run_cache_probe(
        tmp_path, REEXPORT_CONFTEST.format(conftest=str(CONFTEST))
    )
    assert "2 passed" in proc.stdout, proc.stdout + proc.stderr
    assert proc.returncode == 0, proc.stdout + proc.stderr


FUNCTION_SCOPE_CONTROL = '''\
import importlib.util
import pathlib

import pytest

repo_conftest_path = pathlib.Path({conftest!r})
spec = importlib.util.spec_from_file_location("repo_root_conftest", repo_conftest_path)
repo_conftest = importlib.util.module_from_spec(spec)
spec.loader.exec_module(repo_conftest)


@pytest.fixture
def catalog():
    body = repo_conftest.catalog.__pytest_wrapped__.obj
    return body()
'''


def test_session_scope_probe_rejects_a_function_scoped_fixture(tmp_path):
    proc = _run_cache_probe(
        tmp_path, FUNCTION_SCOPE_CONTROL.format(conftest=str(CONFTEST))
    )
    assert proc.returncode != 0, proc.stdout + proc.stderr
    assert "not session-scoped" in proc.stdout, proc.stdout + proc.stderr


def test_probe_left_no_stub_behind_in_sys_modules():
    for name in LAZY_MODULES.values():
        module = sys.modules.get(name)
        if module is None:
            continue
        origin = getattr(module, "__file__", None)
        assert origin and Path(origin).is_file(), (
            f"{name} is still a throwaway stub from an earlier probe test"
        )


@pytest.mark.parametrize(
    "ini", ("pytest.ini", "pyproject.toml", "setup.cfg", "tox.ini")
)
def test_no_ini_pythonpath_option_is_required(ini):
    path = ROOT / ini
    if not path.is_file():
        return
    setting = re.compile(r"^[ \t]*pythonpath[ \t]*[=:]", re.MULTILINE)
    assert not setting.search(path.read_text()), (
        f"{ini} must not be the reason imports work"
    )
