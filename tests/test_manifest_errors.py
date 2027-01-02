"""End-to-end tests of what sacrist says about a mistake in the manifest."""

import pathlib
import subprocess
import sys

import helpers


def _errors(
    tmp_path: pathlib.Path, manifest: str, command: str = "build"
) -> list[str]:
    """Runs a command on a package with a manifest that has mistakes.

    Args:
        tmp_path: The directory to create the package in.
        manifest: The text of the manifest.
        command: The command of sacrist to run.

    Returns:
        What follows the path of the manifest in each line of the error.
    """
    package = tmp_path / "hello"
    if not package.exists():
        helpers.hello_world(tmp_path)
    path = package / "sacrist.toml"
    path.write_text(manifest, encoding="utf-8")

    result = helpers.sacrist(command, cwd=package)

    assert result.returncode == 1, manifest
    assert result.stdout == "", manifest
    assert "Traceback" not in result.stderr, manifest
    assert not (package / "build").exists(), manifest
    lines = result.stderr.splitlines()
    prefix = f"error: {path}:"
    for line in lines:
        assert line.startswith(prefix), result.stderr
    return [line.removeprefix(prefix).strip() for line in lines]


def test_invalid_toml_reports_the_file_the_line_and_the_column(
    tmp_path: pathlib.Path,
) -> None:
    errors = _errors(tmp_path, '[package]\nname = "hello"\ncxx =\n')

    assert len(errors) == 1
    assert errors[0].startswith("3:6: invalid TOML: ")


def test_a_manifest_that_is_not_utf8_is_refused(tmp_path: pathlib.Path) -> None:
    package = helpers.hello_world(tmp_path)
    path = package / "sacrist.toml"
    path.write_bytes(b'[package]\nname = "hell\xff"\n')

    built = helpers.sacrist("build", cwd=package)

    assert built.returncode == 1
    assert "Traceback" not in built.stderr
    assert built.stderr == f"error: {path}: the file is not UTF-8 text\n"


def test_a_key_defined_twice_reports_the_line(tmp_path: pathlib.Path) -> None:
    errors = _errors(tmp_path, '[package]\nname = "hello"\nname = "hello"\n')

    assert len(errors) == 1
    assert errors[0].startswith("3:")


def test_an_unknown_table_is_an_error_that_suggests_the_closest(
    tmp_path: pathlib.Path,
) -> None:
    errors = _errors(
        tmp_path, '[package]\nname = "hello"\n\n[lint]\ndeny = true\n'
    )

    assert errors == ["unknown table [lint]: did you mean [lints]?"]


def test_an_unknown_table_like_no_other_lists_the_tables(
    tmp_path: pathlib.Path,
) -> None:
    errors = _errors(tmp_path, '[package]\nname = "hello"\n\n[zzz]\n')

    assert errors == [
        (
            "unknown table [zzz]: the tables are [package], [lib], [[bin]], "
            "[lints], [profile], [dependencies] and [dev-dependencies]"
        )
    ]


def test_an_unknown_key_is_an_error_that_suggests_the_closest(
    tmp_path: pathlib.Path,
) -> None:
    errors = _errors(
        tmp_path, '[package]\nname = "hello"\nstdlibs = "libc++"\n'
    )

    assert errors == ["[package]: unknown key stdlibs: did you mean stdlib?"]


def test_an_unknown_key_like_no_other_lists_the_keys(
    tmp_path: pathlib.Path,
) -> None:
    errors = _errors(tmp_path, '[package]\nname = "hello"\n\n[lib]\nzzz = 1\n')

    assert errors == [
        "[lib]: unknown key zzz: the keys are type and whole-archive"
    ]


def test_an_unknown_key_of_a_bin_table_says_which_table(
    tmp_path: pathlib.Path,
) -> None:
    errors = _errors(
        tmp_path,
        '[package]\nname = "hello"\n'
        '\n[[bin]]\nname = "one"\npath = "src/main.cpp"\n'
        '\n[[bin]]\nname = "two"\npaths = "src/main.cpp"\n',
    )

    assert errors == [
        "[[bin]] #2: unknown key paths: did you mean path?",
        (
            '[[bin]] #2: path is missing, and there is no source for "two": '
            'sacrist looked for "src/bin/two.cpp", "src/bin/two.cc", '
            '"src/bin/two.cxx", "src/bin/two.c" and "src/bin/two/main.cpp"'
        ),
    ]


def test_a_key_outside_any_table_is_an_error(tmp_path: pathlib.Path) -> None:
    errors = _errors(tmp_path, 'cxx = 20\n\n[package]\nname = "hello"\n')

    assert errors == [
        (
            "unknown key cxx outside a table: the tables are [package], [lib], "
            "[[bin]], [lints], [profile], [dependencies] and [dev-dependencies]"
        )
    ]


def test_package_metadata_is_ignored(tmp_path: pathlib.Path) -> None:
    package = helpers.hello_world(tmp_path)
    with (package / "sacrist.toml").open("a", encoding="utf-8") as manifest:
        manifest.write(
            "\n[package.metadata]\nanything = 1\n"
            '\n[package.metadata.fuzz]\ntargets = ["parse"]\n'
        )

    ran = helpers.sacrist("run", cwd=package)

    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == "Hello, world!\n"
    assert "error" not in ran.stderr


def test_a_value_of_the_wrong_type_says_what_was_found_and_what_is_accepted(
    tmp_path: pathlib.Path,
) -> None:
    cases = {
        "[package]\nname = 3\n": ("[package]: name is 3, but must be a string"),
        '[package]\nname = "hello"\nversion = 1.0\n': (
            "[package]: version is 1.0, but must be a string"
        ),
        '[package]\nname = "hello"\ncxx = "20"\n': (
            '[package]: cxx is "20", but must be one of 98, 11, 14, 17, 20, '
            "23 or 26"
        ),
        '[package]\nname = "hello"\ncxx = true\n': (
            "[package]: cxx is true, but must be one of 98, 11, 14, 17, 20, "
            "23 or 26"
        ),
        '[package]\nname = "hello"\ncxx = 20.0\n': (
            "[package]: cxx is 20.0, but must be one of 98, 11, 14, 17, 20, "
            "23 or 26"
        ),
        '[package]\nname = "hello"\nstdlib = ["libc++"]\n': (
            '[package]: stdlib is ["libc++"], but must be "libstdc++" or '
            '"libc++"'
        ),
        '[package]\nname = "hello"\n[lib]\nwhole-archive = "yes"\n': (
            '[lib]: whole-archive is "yes", but must be true or false'
        ),
        '[package]\nname = "hello"\n[lints]\ndeny = 1\n': (
            "[lints]: deny is 1, but must be true or false"
        ),
        '[package]\nname = "hello"\n[lints.warnings]\nall = true\n': (
            "[lints]: warnings is a table, but must be an array of strings"
        ),
        '[package]\nname = "hello"\n[lints]\nwarnings = ["all", 2]\n': (
            '[lints]: warnings is ["all", 2], but must be an array of strings'
        ),
        '[package]\nname = "hello"\n[[bin]]\nname = "x"\npath = 1979-05-27\n': (
            "[[bin]] #1: path is 1979-05-27, but must be the path of a "
            "source, from the root of the package"
        ),
    }
    for manifest, error in cases.items():
        assert _errors(tmp_path, manifest) == [error], manifest


def test_an_invalid_value_says_what_was_found_and_what_is_accepted(
    tmp_path: pathlib.Path,
) -> None:
    cases = {
        '[package]\nname = "hello"\ncxx = 21\n': (
            "[package]: cxx is 21, but must be one of 98, 11, 14, 17, 20, "
            "23 or 26"
        ),
        '[package]\nname = "hello"\nstdlib = "msvc"\n': (
            '[package]: stdlib is "msvc", but must be "libstdc++" or "libc++"'
        ),
        '[package]\nname = "hello"\n[lib]\ntype = "dynamic"\n': (
            '[lib]: type is "dynamic", but must be "static" or "shared"'
        ),
        '[package]\nname = "hello"\n[lints]\nwarnings = ["-Wall"]\n': (
            '[lints]: warnings has "-Wall", but must have the names of '
            'warnings without -W, such as "no-unused-parameter"'
        ),
        '[package]\nname = "hello"\n[lints]\nwarnings = ["error=shadow"]\n': (
            '[lints]: warnings has "error=shadow", but must leave to deny '
            "whether the warnings are errors"
        ),
        '[package]\nname = "hello"\n[[bin]]\nname = "x"\npath = ""\n': (
            '[[bin]] #1: path is "", but must be the path of a source, from '
            "the root of the package"
        ),
        '[package]\nname = "hello"\n[[bin]]\nname = "x"\npath = "../x.cpp"\n': (
            '[[bin]] #1: path is "../x.cpp", which is outside the package'
        ),
    }
    for manifest, error in cases.items():
        assert _errors(tmp_path, manifest) == [error], manifest


def test_a_table_of_the_wrong_type_says_what_is_accepted(
    tmp_path: pathlib.Path,
) -> None:
    package = '[package]\nname = "hello"\n'
    cases = {
        'package = "hello"\n': (
            'package is "hello", but must be a table, as in [package]'
        ),
        'lints = ["all"]\n' + package: (
            'lints is ["all"], but must be a table, as in [lints]'
        ),
        "lib = false\n" + package: (
            "lib is false, but must be a table, as in [lib]"
        ),
        package + '[bin]\nname = "x"\npath = "src/main.cpp"\n': (
            "bin is a table, but must be an array of tables, as in [[bin]]"
        ),
        'bin = ["src/main.cpp"]\n' + package: (
            'bin is ["src/main.cpp"], but must be an array of tables, as in '
            "[[bin]]"
        ),
        package + "[[lints]]\ndeny = true\n": (
            "lints is an array of tables, but must be a table, as in [lints]"
        ),
    }
    for manifest, error in cases.items():
        assert _errors(tmp_path, manifest) == [error], manifest


def test_what_the_manifest_must_have_is_reported_when_missing(
    tmp_path: pathlib.Path,
) -> None:
    cases = {
        "": ["the [package] table is missing"],
        "[lints]\ndeny = true\n": ["the [package] table is missing"],
        '[package]\nversion = "0.1.0"\n': [
            "[package]: name is missing: it must be a string"
        ],
        '[package]\nname = "hello"\n[[bin]]\n': [
            "[[bin]] #1: name is missing: it must be a string",
        ],
    }
    for manifest, errors in cases.items():
        assert _errors(tmp_path, manifest) == errors, manifest


def test_every_mistake_is_reported_in_one_run(tmp_path: pathlib.Path) -> None:
    errors = _errors(
        tmp_path,
        "[package]\n"
        'name = "he llo"\n'
        "cxx = 21\n"
        'stdlibs = "libc++"\n'
        "\n[lib]\n"
        'type = "dynamic"\n'
        "\n[[bin]]\n"
        'name = "9lives"\n'
        "path = 1\n"
        "\n[lints]\n"
        'warnings = ["-Wall", "error"]\n'
        "deny = 1\n"
        "\n[override]\n"
        "\n[tool]\n",
    )

    assert len(errors) == 11, errors
    assert errors[0].startswith("[package]: cxx is 21")
    assert errors[1].startswith("[package]: unknown key stdlibs")
    assert errors[2].startswith('[package]: name is "he llo"')
    assert errors[3].startswith('[lib]: type is "dynamic"')
    assert errors[4].startswith("[[bin]] #1: path is 1")
    assert errors[5].startswith('[[bin]] #1: name is "9lives"')
    assert errors[6].startswith("[lints]: deny is 1")
    assert errors[7].startswith('[lints]: warnings has "-Wall"')
    assert errors[8].startswith('[lints]: warnings has "error"')
    assert errors[9] == (
        "[override] is not supported yet: it is planned for a later version "
        "of sacrist"
    )
    assert errors[10].startswith("unknown table [tool]")


def test_a_package_name_that_breaks_the_rule_is_refused(
    tmp_path: pathlib.Path,
) -> None:
    rule = (
        "but must have only letters, digits, '-' and '_', and start with a "
        "letter"
    )
    for name in ("he llo", "9lives", "", "olá", "a.b", "a$b", "-a"):
        errors = _errors(tmp_path, f'[package]\nname = "{name}"\n')

        assert errors == [f'[package]: name is "{name}", {rule}'], name


def test_new_applies_the_rule_of_package_names(tmp_path: pathlib.Path) -> None:
    for name in ("he llo", "9lives", "olá", "a.b"):
        result = helpers.sacrist("new", name, cwd=tmp_path)

        assert result.returncode == 1, name
        assert result.stderr == (
            f"error: {name!r} is not a valid package name: it must have "
            "only letters, digits, '-' and '_', and start with a letter\n"
        ), name
        assert not (tmp_path / name).exists(), name


def test_new_accepts_what_the_rule_of_package_names_accepts(
    tmp_path: pathlib.Path,
) -> None:
    for name in ("a", "Net-2_x"):
        assert helpers.sacrist("new", name, cwd=tmp_path).returncode == 0, name
        assert helpers.sacrist("build", cwd=tmp_path / name).returncode == 0


def test_a_table_planned_for_a_later_version_is_not_supported_yet(
    tmp_path: pathlib.Path,
) -> None:
    for table in ("override", "workspace"):
        errors = _errors(tmp_path, f'[package]\nname = "hello"\n\n[{table}]\n')

        name = table.split(".")[0]
        assert errors == [
            (
                f"[{name}] is not supported yet: it is planned for a later "
                "version of sacrist"
            )
        ], table


def test_run_reports_the_mistakes_of_the_manifest_too(
    tmp_path: pathlib.Path,
) -> None:
    errors = _errors(
        tmp_path, '[package]\nname = "hello"\n\n[lint]\n', command="run"
    )

    assert errors == ["unknown table [lint]: did you mean [lints]?"]


def test_an_integer_with_too_many_digits_is_a_mistake_of_the_manifest(
    tmp_path: pathlib.Path,
) -> None:
    digits = "1" * 5000
    for manifest in (
        f'[package]\nname = "hello"\ncxx = {digits}\n',
        f'[package]\nname = "hello"\n\n[package.metadata]\nx = {digits}\n',
    ):
        errors = _errors(tmp_path, manifest)

        assert len(errors) == 1
        assert errors[0].endswith(
            ": invalid TOML: an integer has more than 4300 digits"
        )
        assert errors[0].startswith(("3:7:", "5:5:"))


def test_values_nested_too_deeply_are_a_mistake_of_the_manifest(
    tmp_path: pathlib.Path,
) -> None:
    package = '[package]\nname = "hello"\n'
    for manifest in (
        f"{package}cxx = {'[' * 3000}{']' * 3000}\n",
        f"{package}\n[package.metadata]\nx = {'[' * 3000}{']' * 3000}\n",
        f"{package}\n[package.metadata]\nx = {'{a=' * 3000}1{'}' * 3000}\n",
    ):
        errors = _errors(tmp_path, manifest)

        assert errors == [
            "invalid TOML: its arrays or inline tables are nested too deeply"
        ]


def test_values_nested_deeply_in_what_is_read_are_shown_shortened(
    tmp_path: pathlib.Path,
) -> None:
    errors = _errors(
        tmp_path,
        f'[package]\nname = "hello"\ncxx = {"[" * 150}{"]" * 150}\n',
    )

    assert errors == [
        (
            "[package]: cxx is [[...]], but must be one of 98, 11, 14, 17, 20, "
            "23 or 26"
        )
    ]


def test_what_the_manifest_holds_is_never_printed_raw(
    tmp_path: pathlib.Path,
) -> None:
    forged = r'"a\u001b[31mRED\nerror: fake\u202e\u009b"'
    shown = r'"a\u001b[31mRED\nerror: fake\u202e\u009b"'
    cases = {
        f'{forged} = 1\n[package]\nname = "hello"\n': (
            f"unknown key {shown} outside a table: the tables are "
            "[package], [lib], [[bin]], [lints], [profile], "
            "[dependencies] and [dev-dependencies]"
        ),
        f'[package]\nname = "hello"\n{forged} = 1\n': (
            f"[package]: unknown key {shown}: the keys are name, version, "
            "edition, cxx, stdlib, exceptions, rtti and metadata"
        ),
        f'[package]\nname = "hello"\n[{forged}]\n': (
            f"unknown table [{shown}]: the tables are [package], [lib], "
            "[[bin]], [lints], [profile], [dependencies] and [dev-dependencies]"
        ),
        f'[package]\nname = "hello"\n[lib]\ntype = {forged}\n': (
            f'[lib]: type is {shown}, but must be "static" or "shared"'
        ),
        f'[package]\nname = "hello"\n[lib]\ntype = [{forged}]\n': (
            f'[lib]: type is [{shown}], but must be "static" or "shared"'
        ),
        f'[package]\nname = "hello"\n[lints]\nwarnings = [{forged}]\n': (
            f"[lints]: warnings has {shown}, but must have the names of "
            'warnings without -W, such as "no-unused-parameter"'
        ),
        f'[package]\nname = "hello"\n[[bin]]\nname = "x"\npath = {forged}\n': (
            f"[[bin]] #1: path is {shown}, which does not exist"
        ),
        f'[package]\nname = "hello"\n{forged} = 1\n{forged} = 2\n': (
            "4:46: invalid TOML: Cannot overwrite a value"
        ),
    }
    for manifest, error in cases.items():
        assert _errors(tmp_path, manifest) == [error], manifest


def test_a_long_name_or_value_is_shortened_with_a_mark(
    tmp_path: pathlib.Path,
) -> None:
    long = "a" * 5000
    start = "a" * 120
    cases = {
        f'[package]\nname = "hello"\n{long} = 1\n': (
            f'[package]: unknown key "{start}"... (5000 characters): the '
            "keys are name, version, edition, cxx, stdlib, exceptions, rtti "
            "and metadata"
        ),
        f'[package]\nname = "hello"\n[lib]\ntype = "{long}"\n': (
            f'[lib]: type is "{start}"... (5000 characters), but must be '
            '"static" or "shared"'
        ),
        f'[package]\nname = "hello"\ncxx = {"1" * 4000}\n': (
            f"[package]: cxx is {'1' * 120}... (4000 characters), but must "
            "be one of 98, 11, 14, 17, 20, 23 or 26"
        ),
        f'[package]\nname = "hello"\ncxx = 0x{"f" * 10000}\n': (
            f"[package]: cxx is 0x{'f' * 118}... (10002 characters), but "
            "must be one of 98, 11, 14, 17, 20, 23 or 26"
        ),
        f'[package]\nname = "hello"\ncxx = [{"1, " * 500}]\n': (
            "[package]: cxx is [1, 1, 1, 1, 1, 1, 1, 1, ... (500 items)], "
            "but must be one of 98, 11, 14, 17, 20, 23 or 26"
        ),
    }
    for manifest, error in cases.items():
        assert _errors(tmp_path, manifest) == [error], manifest[:80]


def test_the_mistakes_of_a_bin_table_that_need_the_files_come_with_the_rest(
    tmp_path: pathlib.Path,
) -> None:
    package = helpers.hello_world(tmp_path)
    (package / "tools").mkdir()
    (package / "src" / "bin").mkdir()
    for path in ("tools/a.cpp", "tools/a;b.cpp", "tools/a.h"):
        (package / path).write_text("int main() { return 0; }\n")
    (package / "src" / "bin" / "client.cpp").write_text("int main() {}\n")

    def table(name: str, path: str) -> str:
        return f'\n[[bin]]\nname = "{name}"\npath = "{path}"\n'

    errors = _errors(
        tmp_path,
        '[package]\nname = "hello"\ncxx = 21\n'
        + table("missing", "tools/missing.cpp")
        + table("directory", "tools")
        + table("header", "tools/a.h")
        + table("semicolon", "tools/a;b.cpp")
        + table("first", "tools/a.cpp")
        + table("second", "tools/../tools/a.cpp")
        + table("first", "src/main.cpp")
        + table("client", "tools/a.cpp")
        + table("hello", "src/bin/client.cpp")
        + "\n[lint]\n",
    )

    assert errors == [
        "[package]: cxx is 21, but must be one of 98, 11, 14, 17, 20, 23 or 26",
        '[[bin]] #1: path is "tools/missing.cpp", which does not exist',
        (
            '[[bin]] #2: path is "tools", which is a directory, but must be a '
            ".cpp, .cc, .cxx or .c file"
        ),
        (
            '[[bin]] #3: path is "tools/a.h", but must be a .cpp, .cc, .cxx or '
            ".c file"
        ),
        (
            '[[bin]] #4: path is "tools/a;b.cpp", but the path of a source '
            "cannot have ';'"
        ),
        (
            '[[bin]] #6: path is "tools/../tools/a.cpp", which is the path of '
            "[[bin]] #5 too"
        ),
        (
            '[[bin]] #8: path is "tools/a.cpp", which is the path of [[bin]] '
            "#5 too"
        ),
        '[[bin]] #7: name is "first", which is the name of [[bin]] #5 too',
        "unknown table [lint]: did you mean [lints]?",
    ]


def test_a_declared_binary_named_as_one_found_in_src_is_a_mistake(
    tmp_path: pathlib.Path,
) -> None:
    package = helpers.hello_world(tmp_path)
    (package / "tools").mkdir()
    (package / "src" / "bin").mkdir()
    (package / "tools" / "a.cpp").write_text("int main() { return 0; }\n")
    (package / "tools" / "b.cpp").write_text("int main() { return 0; }\n")
    (package / "src" / "bin" / "client.cpp").write_text("int main() {}\n")

    errors = _errors(
        tmp_path,
        '[package]\nname = "hello"\n'
        '\n[[bin]]\nname = "client"\npath = "tools/a.cpp"\n'
        '\n[[bin]]\nname = "hello"\npath = "tools/b.cpp"\n'
        "\n[lint]\n",
    )

    assert errors == [
        (
            '[[bin]] #1: name is "client", which is the name of the binary in '
            "src/bin/client.cpp too"
        ),
        (
            '[[bin]] #2: name is "hello", which is the name of the binary in '
            "src/main.cpp too"
        ),
        "unknown table [lint]: did you mean [lints]?",
    ]


def test_a_key_with_no_name_is_shown_in_quotes(tmp_path: pathlib.Path) -> None:
    errors = _errors(tmp_path, '[package]\nname = "hello"\n"" = 1\n')

    assert errors == [
        (
            '[package]: unknown key "": the keys are name, version, '
            "edition, cxx, stdlib, exceptions, rtti and metadata"
        )
    ]


def test_a_table_where_a_table_takes_none_is_called_a_table(
    tmp_path: pathlib.Path,
) -> None:
    package = '[package]\nname = "hello"\n'
    cases = {
        package + "[lints.x]\n": (
            "[lints]: x is a table, which [lints] does not take: the keys "
            "are preset, warnings and deny"
        ),
        package + "[[lib.typ]]\n": (
            "[lib]: typ is an array of tables, which [lib] does not take: "
            "did you mean type?"
        ),
        package + '[package.metadat]\nfuzz = "x"\n': (
            "[package]: metadat is a table, which [package] does not take: "
            "did you mean metadata?"
        ),
    }
    for manifest, error in cases.items():
        assert _errors(tmp_path, manifest) == [error], manifest


def test_the_same_mistake_is_reported_once(tmp_path: pathlib.Path) -> None:
    errors = _errors(
        tmp_path,
        '[package]\nname = "hello"\n'
        '\n[lints]\nwarnings = ["-Wall", "all", "-Wall", "error", "error"]\n',
    )

    assert errors == [
        (
            '[lints]: warnings has "-Wall", but must have the names of '
            'warnings without -W, such as "no-unused-parameter"'
        ),
        (
            '[lints]: warnings has "error", but must leave to deny whether the '
            "warnings are errors"
        ),
    ]


def test_a_byte_order_mark_is_named(tmp_path: pathlib.Path) -> None:
    errors = _errors(tmp_path, '\ufeff[package]\nname = "hello"\n')

    assert errors == [
        (
            "1:1: the file starts with a byte order mark, which a manifest "
            "must not have"
        )
    ]


def test_a_carriage_return_is_only_part_of_a_line_break(
    tmp_path: pathlib.Path,
) -> None:
    package = helpers.hello_world(tmp_path)
    path = package / "sacrist.toml"
    text = '[package]\nname = "hello" # the name\rcxx = 20\n'
    path.write_text(text, encoding="utf-8", newline="")

    # Alone, it is not a line break for TOML: the rest would be hidden in what
    # looks like a comment.
    cleaned = helpers.sacrist("clean", cwd=package)

    assert cleaned.returncode == 1
    assert cleaned.stderr.startswith(f"error: {path}:2:26: invalid TOML: ")
    assert cleaned.stderr.endswith("character '\\r'\n")

    path.write_text(text.replace("\r", "\r\n"), encoding="utf-8", newline="")
    cleaned = helpers.sacrist("clean", cwd=package)
    assert cleaned.returncode == 0, cleaned.stderr


def test_input_that_does_not_end_is_reported_at_the_end_of_the_file(
    tmp_path: pathlib.Path,
) -> None:
    cases = {
        '[package]\nname = "hello': "Unterminated string",
        "[package": "Expected ']' at the end of a table declaration",
        '[package]\nname = "hello"\n[lints]\nwarnings = ["all",\n': (
            "Invalid value"
        ),
    }
    for manifest, message in cases.items():
        errors = _errors(tmp_path, manifest)

        assert errors == [f"at the end of the file: invalid TOML: {message}"]


def _clean_soon(package: pathlib.Path) -> subprocess.CompletedProcess[str]:
    """Runs `sacrist clean`, which has half a minute to read the manifest.

    Returns:
        The finished process.
    """
    return subprocess.run(
        [sys.executable, "-m", "sacrist", "clean"],
        cwd=package,
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )


def test_a_manifest_with_very_many_names_takes_no_time(
    tmp_path: pathlib.Path,
) -> None:
    package = helpers.hello_world(tmp_path)
    targets = ", ".join(f'"target{number}"' for number in range(100_000))
    helpers.set_dependencies(
        package, f'x = {{ git = "../x", targets = [{targets}] }}'
    )

    cleaned = _clean_soon(package)

    assert cleaned.returncode == 0, cleaned.stderr


def test_a_manifest_with_very_many_mistakes_takes_no_time(
    tmp_path: pathlib.Path,
) -> None:
    package = helpers.hello_world(tmp_path)
    targets = ", ".join(f'"{number} "' for number in range(100_000))
    helpers.set_dependencies(
        package, f'x = {{ git = "../x", targets = [{targets}] }}'
    )

    cleaned = _clean_soon(package)

    assert cleaned.returncode == 1
    lines = cleaned.stderr.splitlines()
    assert len(lines) == 100_000
    assert ': [dependencies.x]: targets has "99999 ", but' in lines[-1]
