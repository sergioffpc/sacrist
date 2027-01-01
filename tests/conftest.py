"""Keeps the tests away from the caches of whoever runs them."""

import os
import pathlib

import pytest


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
