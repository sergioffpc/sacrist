"""End-to-end tests of the `[lints]` table: the compiler warnings."""

import json
import pathlib

import helpers
import pytest

# The unused variable is reported by the `all` warnings, and the unused
# parameter by the `extra` ones. Clang reports neither by default.
_MAIN_WITH_WARNINGS = """\
int Twice(int value, int unused_parameter) { return 2 * value; }

int main() {
  int unused_variable = 0;
  return Twice(0, 0);
}
"""

_PACKAGE = '[package]\nname = "hello"\n'


def _new_package(tmp_path: pathlib.Path, lints: str = "") -> pathlib.Path:
    """Creates a package whose binary has an `all` and an `extra` warning.

    Args:
        tmp_path: The directory to create the package in.
        lints: What the manifest holds after the `[package]` table.

    Returns:
        The root of the package.
    """
    package = helpers.hello_world(tmp_path)
    helpers.write_main(package, _MAIN_WITH_WARNINGS)
    _write_manifest(package, lints)
    return package


def _write_manifest(package: pathlib.Path, lints: str) -> None:
    """Replaces the manifest of a package.

    Args:
        package: The root of the package.
        lints: What the manifest holds after the `[package]` table.
    """
    (package / "sacrist.toml").write_text(_PACKAGE + lints, encoding="utf-8")


def test_with_no_lints_table_the_all_and_extra_warnings_are_on(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)

    built = helpers.sacrist("build", cwd=package)

    assert built.returncode == 0, built.stderr
    assert "main.cpp:4" in built.stderr
    assert "[-Wunused-variable]" in built.stderr
    assert "main.cpp:1" in built.stderr
    assert "[-Wunused-parameter]" in built.stderr
    assert (package / "build" / "debug" / "hello").is_file()


def test_a_warning_can_be_switched_off_by_name(tmp_path: pathlib.Path) -> None:
    package = _new_package(
        tmp_path,
        '[lints]\nwarnings = ["all", "extra", "no-unused-parameter"]\n',
    )

    built = helpers.sacrist("build", cwd=package)

    assert built.returncode == 0, built.stderr
    assert "[-Wunused-variable]" in built.stderr
    assert "unused-parameter" not in built.stderr


def test_the_warnings_replace_the_default_list(tmp_path: pathlib.Path) -> None:
    package = _new_package(
        tmp_path, '[lints]\nwarnings = ["unused-parameter"]\n'
    )

    built = helpers.sacrist("build", cwd=package)

    assert built.returncode == 0, built.stderr
    assert "[-Wunused-parameter]" in built.stderr
    assert "unused-variable" not in built.stderr


def test_an_empty_list_of_warnings_switches_the_defaults_off(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path, "[lints]\nwarnings = []\n")

    built = helpers.sacrist("build", cwd=package)

    assert built.returncode == 0, built.stderr
    assert "unused" not in built.stderr
    assert "generated" not in built.stderr


def test_a_lints_table_without_warnings_keeps_the_default_list(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path, "[lints]\ndeny = false\n")

    built = helpers.sacrist("build", cwd=package)

    assert built.returncode == 0, built.stderr
    assert "[-Wunused-variable]" in built.stderr
    assert "[-Wunused-parameter]" in built.stderr


def test_deny_turns_warnings_into_errors_and_fails_the_build(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path, "[lints]\ndeny = true\n")

    built = helpers.sacrist("build", cwd=package)
    ran = helpers.sacrist("run", cwd=package)

    for result in (built, ran):
        assert result.returncode != 0
        assert "error: unused variable" in result.stderr
        assert "[-Werror,-Wunused-variable]" in result.stderr
        assert "[-Werror,-Wunused-parameter]" in result.stderr
        assert "Traceback" not in result.stderr
    assert not (package / "build" / "debug" / "hello").exists()


def test_deny_does_not_fail_a_build_with_no_warnings(
    tmp_path: pathlib.Path,
) -> None:
    package = helpers.hello_world(tmp_path)
    _write_manifest(package, "[lints]\ndeny = true\n")

    ran = helpers.sacrist("run", cwd=package)

    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == "Hello, world!\n"


def test_a_change_in_lints_takes_effect_on_the_next_build(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    first = helpers.sacrist("build", cwd=package)
    assert first.returncode == 0, first.stderr

    _write_manifest(package, "[lints]\ndeny = true\n")
    denied = helpers.sacrist("build", cwd=package)

    assert denied.returncode != 0
    assert "[-Werror,-Wunused-variable]" in denied.stderr

    _write_manifest(package, '[lints]\nwarnings = ["unused-parameter"]\n')
    changed = helpers.sacrist("build", cwd=package)

    assert changed.returncode == 0, changed.stderr
    assert "[-Wunused-parameter]" in changed.stderr
    assert "unused-variable" not in changed.stderr

    _write_manifest(package, "")
    restored = helpers.sacrist("build", cwd=package)

    assert restored.returncode == 0, restored.stderr
    assert "[-Wunused-variable]" in restored.stderr
    assert "[-Wunused-parameter]" in restored.stderr


def test_a_mistake_in_the_lints_table_is_refused(
    tmp_path: pathlib.Path,
) -> None:
    mistakes = {
        "[lints.warnings]\nall = true\n": "warnings",
        '[lints]\nwarnings = "all"\n': "warnings",
        "[lints]\nwarnings = [1]\n": "warnings",
        '[lints]\nwarnings = ["all -O3"]\n': "all -O3",
        '[lints]\nwarnings = ["-Wall"]\n': "-Wall",
        '[lints]\nwarnings = [""]\n': 'warnings has ""',
        '[lints]\ndeny = "yes"\n': "deny",
        '[lints]\nwarning = ["all"]\n': "warning",
    }
    package = _new_package(tmp_path)
    for lints, mention in mistakes.items():
        _write_manifest(package, lints)

        built = helpers.sacrist("build", cwd=package)

        assert built.returncode == 1, lints
        assert "sacrist.toml" in built.stderr, lints
        assert mention in built.stderr, lints
        assert "Traceback" not in built.stderr, lints
        assert not (package / "build").exists(), lints


def test_lints_that_is_not_a_table_is_refused(tmp_path: pathlib.Path) -> None:
    package = _new_package(tmp_path)
    (package / "sacrist.toml").write_text(
        'lints = "all"\n' + _PACKAGE, encoding="utf-8"
    )

    built = helpers.sacrist("build", cwd=package)

    assert built.returncode == 1
    assert (
        'sacrist.toml: lints is "all", but must be a table, as in [lints]'
        in built.stderr
    )
    assert "Traceback" not in built.stderr


def test_only_deny_decides_whether_warnings_are_errors(
    tmp_path: pathlib.Path,
) -> None:
    switches = {
        '[lints]\nwarnings = ["all", "error"]\n': '"error"',
        '[lints]\nwarnings = ["error=unused-variable"]\n': (
            '"error=unused-variable"'
        ),
        '[lints]\nwarnings = ["all", "no-error"]\ndeny = true\n': '"no-error"',
        '[lints]\nwarnings = ["all", "no-error=unused-variable"]\n'
        "deny = true\n": '"no-error=unused-variable"',
    }
    package = _new_package(tmp_path)
    for lints, mention in switches.items():
        _write_manifest(package, lints)

        built = helpers.sacrist("build", cwd=package)

        assert built.returncode == 1, lints
        assert "sacrist.toml" in built.stderr, lints
        assert mention in built.stderr, lints
        assert "deny" in built.stderr, lints
        assert "Traceback" not in built.stderr, lints
        assert not (package / "build").exists(), lints


# The last entry of each list decides whether the variable is reported.
@pytest.mark.parametrize("preset", [None, "default", "strict"])
@pytest.mark.parametrize(
    ("warnings", "is_on"),
    [
        (["shadow", "no-shadow"], False),
        (["shadow", "no-shadow", "shadow"], True),
        (["no-shadow", "shadow"], True),
        (["no-shadow", "shadow", "no-shadow"], False),
    ],
)
def test_the_last_entry_of_a_warning_counts(
    tmp_path: pathlib.Path,
    warnings: list[str],
    is_on: bool,
    preset: str | None,
) -> None:
    package = _new_package(
        tmp_path,
        "[lints]\ndeny = false\n"
        + (f'preset = "{preset}"\n' if preset else "")
        + f"warnings = {json.dumps(warnings)}\n",
    )
    helpers.write_main(
        package,
        "int main() {\n"
        "  const int value = 0;\n"
        "  {\n"
        "    const int value = 1;\n"
        "    (void)value;\n"
        "  }\n"
        "  return value;\n"
        "}\n",
    )

    built = helpers.sacrist("build", cwd=package)

    assert built.returncode == 0, built.stderr
    assert ("[-Wshadow]" in built.stderr) == is_on, built.stderr


def test_a_warning_of_the_default_preset_can_be_switched_on_again(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(
        tmp_path,
        '[lints]\npreset = "default"\nwarnings = ["no-all", "all"]\n',
    )

    built = helpers.sacrist("build", cwd=package)

    assert built.returncode == 0, built.stderr
    assert "[-Wunused-variable]" in built.stderr
