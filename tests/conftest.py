"""Keeps the tests away from the ccache and the git of whoever runs them."""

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
def _own_git(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Gives each test no git settings, and no repository around it.

    `sacrist new` runs git. Without this, it would follow the configuration
    of the user and the variables that a git hook sets, and would find the
    repository that the temporary directory may be in.
    """
    for variable in os.environ:
        if variable.startswith("GIT_"):
            monkeypatch.delenv(variable)
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv(
        "GIT_CEILING_DIRECTORIES", str(tmp_path_factory.getbasetemp())
    )
