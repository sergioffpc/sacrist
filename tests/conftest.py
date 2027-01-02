"""Keeps the tests away from the caches and the git of whoever runs them.

It also has the settings of Hypothesis, for the tests that generate files.
"""

import os
import pathlib

import hypothesis
from hypothesis import configuration
from hypothesis.internal import constants_ast
from hypothesis.internal.conjecture import providers
import pytest

# Hypothesis also generates the constants that it finds in the code which it
# takes for local. Any change of `src/sacrist` would change the examples, and so
# would the modules that a process has loaded, or the name of the directory. It
# has no setting for that, so this takes the place of its function.
_NO_CONSTANTS = constants_ast.Constants()


def _without_local_constants() -> None:
    """Keeps Hypothesis from generating the constants in the code.

    Raises:
        RuntimeError: This version of Hypothesis finds them in another way.
    """
    if hasattr(providers, "_get_local_constants"):
        providers._get_local_constants = lambda: _NO_CONSTANTS
        provider = providers.HypothesisProvider(None)
        if getattr(provider, "_local_constants", None) is _NO_CONSTANTS:
            return
    raise RuntimeError(
        f"Hypothesis {hypothesis.__version__} does not take the constants in "
        "the code from where tests/conftest.py says, so the examples would "
        "change with the code: find out how to leave them out"
    )


_without_local_constants()

# The examples of each run of the tests are the same, on any machine: nothing
# that failed before is kept on disk, and nothing depends on the time. They only
# change with the test, the strategies, and the versions of Python and of
# Hypothesis.
hypothesis.settings.register_profile(
    "same",
    max_examples=60,
    derandomize=True,
    database=None,
    deadline=None,
    suppress_health_check=[hypothesis.HealthCheck.too_slow],
)
# What the weekly job of CI runs: other examples each time, and many more.
hypothesis.settings.register_profile(
    "long",
    hypothesis.settings.get_profile("same"),
    max_examples=10_000,
    derandomize=False,
)
hypothesis.settings.load_profile("same")


@pytest.fixture(scope="session", autouse=True)
def _own_hypothesis(tmp_path_factory: pytest.TempPathFactory) -> None:
    """Keeps what Hypothesis writes out of the checkout."""
    configuration.set_hypothesis_home_dir(tmp_path_factory.mktemp("hypothesis"))


@pytest.fixture(autouse=True)
def _own_ccache(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Gives each test an empty ccache directory and no ccache settings.

    A build under test uses ccache when it is installed. Without this, it
    would read and fill the cache of the user, under the user's configuration.
    """
    for variable in os.environ:
        if variable.startswith("CCACHE_"):
            monkeypatch.delenv(variable)
    home: pathlib.Path = tmp_path_factory.mktemp("ccache")
    monkeypatch.setenv("CCACHE_DIR", str(home / "cache"))
    monkeypatch.setenv("CCACHE_CONFIGPATH", str(home / "ccache.conf"))


@pytest.fixture(autouse=True)
def _own_home(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Gives each test an empty directory for the dependencies.

    Without this, a build under test would clone and build them in the
    `~/.sacrist` of the user.
    """
    home: pathlib.Path = tmp_path_factory.mktemp("sacrist-home")
    monkeypatch.setenv("SACRIST_HOME", str(home))


@pytest.fixture(autouse=True)
def _own_git(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Gives each test no git settings, and no repository around it.

    sacrist runs git, and so do the tests. Without this, git would follow the
    configuration of the user and the variables that a git hook sets, and
    would find the repository that the temporary directory may be in.
    """
    for variable in os.environ:
        if variable.startswith("GIT_"):
            monkeypatch.delenv(variable)
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv(
        "GIT_CEILING_DIRECTORIES", str(tmp_path_factory.getbasetemp())
    )
