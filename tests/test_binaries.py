"""End-to-end tests of a package with several binaries."""

import pathlib
import subprocess

import helpers

_GREETING_H = """\
#pragma once

#include <string>

namespace hello {

std::string Greeting();

}  // namespace hello
"""

_GREETING_CC = """\
#include "hello/greeting.h"

namespace hello {

std::string Greeting() { return "Hello from the library!"; }

}  // namespace hello
"""

# The main of a binary that says its name and what the library gives it.
_LIBRARY_MAIN = """\
#include <iostream>

#include "hello/greeting.h"

int main() {{
  std::cout << "{name}: " << hello::Greeting() << "\\n";
  return 0;
}}
"""

# The main of a binary in a directory, with a source and a header of its own.
_SERVER_MAIN = """\
#include <iostream>

#include "port.h"

int main() {
  std::cout << "server on port " << server::Port() << "\\n";
  return 0;
}
"""

_SERVER_PORT_H = """\
#pragma once

namespace server {

int Port();

}  // namespace server
"""

_SERVER_PORT_CC = """\
#include "port.h"

namespace server {

int Port() { return 8080; }

}  // namespace server
"""


def _new_package(
    tmp_path: pathlib.Path, name: str = "hello", preset: str = "default"
) -> pathlib.Path:
    """Creates a package with a `src/main.cpp`.

    Returns:
        Its root.
    """
    return helpers.hello_world(tmp_path, name, preset=preset)


def _write(package: pathlib.Path, path: str, content: str) -> None:
    """Writes a file of a package, given its path from the root."""
    file = package / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(content, encoding="utf-8")


def _main(text: str) -> str:
    """Returns the main of a binary that prints a line of text."""
    return (
        "#include <iostream>\n"
        "\n"
        "int main() {\n"
        f'  std::cout << "{text}\\n";\n'
        "  return 0;\n"
        "}\n"
    )


def _add_to_manifest(package: pathlib.Path, text: str) -> None:
    """Adds text to the end of the manifest of a package."""
    with (package / "sacrist.toml").open("a", encoding="utf-8") as manifest:
        manifest.write(text)


def _output(binary: pathlib.Path) -> str:
    """Runs a built binary.

    Returns:
        What it prints.
    """
    return subprocess.run(
        [binary], check=True, capture_output=True, text=True
    ).stdout


def test_each_file_in_src_bin_becomes_a_binary_with_its_name(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    _write(package, "src/bin/client.cpp", _main("I am the client"))
    _write(package, "src/bin/admin-tool.cc", _main("I am the admin tool"))

    built = helpers.sacrist("build", cwd=package)

    assert built.returncode == 0, built.stderr
    debug = package / "build" / "debug"
    assert _output(debug / "client") == "I am the client\n"
    assert _output(debug / "admin-tool") == "I am the admin tool\n"
    assert _output(debug / "hello") == "Hello, world!\n"


def test_each_directory_in_src_bin_with_a_main_becomes_a_binary(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    _write(package, "src/bin/server/main.cpp", _SERVER_MAIN)
    _write(package, "src/bin/server/port.h", _SERVER_PORT_H)
    _write(package, "src/bin/server/port.cpp", _SERVER_PORT_CC)

    built = helpers.sacrist("build", cwd=package)

    assert built.returncode == 0, built.stderr
    debug = package / "build" / "debug"
    assert _output(debug / "server") == "server on port 8080\n"
    # The other sources of the directory are part of that binary, and are
    # not binaries themselves.
    assert not (debug / "port").exists()
    assert not (debug / "main").exists()


def test_a_directory_in_src_bin_with_no_main_is_not_a_binary(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    _write(package, "src/bin/notes/draft.cpp", "this is not C++\n")

    built = helpers.sacrist("build", cwd=package)

    assert built.returncode == 0, built.stderr
    debug = package / "build" / "debug"
    assert not (debug / "notes").exists()
    assert not (debug / "draft").exists()


def test_every_binary_is_linked_to_the_library_of_the_package(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    _write(package, "include/hello/greeting.h", _GREETING_H)
    _write(package, "src/greeting.cpp", _GREETING_CC)
    helpers.write_main(package, _LIBRARY_MAIN.format(name="main"))
    _write(package, "src/bin/file.cpp", _LIBRARY_MAIN.format(name="file"))
    _write(
        package,
        "src/bin/directory/main.cpp",
        _LIBRARY_MAIN.format(name="directory"),
    )
    _write(package, "tools/declared.cpp", _LIBRARY_MAIN.format(name="declared"))
    _add_to_manifest(
        package, '\n[[bin]]\nname = "declared"\npath = "tools/declared.cpp"\n'
    )

    built = helpers.sacrist("build", cwd=package)

    assert built.returncode == 0, built.stderr
    debug = package / "build" / "debug"
    assert _output(debug / "hello") == "main: Hello from the library!\n"
    assert _output(debug / "file") == "file: Hello from the library!\n"
    assert (
        _output(debug / "directory") == "directory: Hello from the library!\n"
    )
    assert _output(debug / "declared") == "declared: Hello from the library!\n"


def test_a_bin_table_declares_a_binary_outside_the_convention(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    _write(package, "tools/report.cpp", _main("I am the report"))
    _add_to_manifest(
        package, '\n[[bin]]\nname = "report"\npath = "tools/report.cpp"\n'
    )

    ran = helpers.sacrist("run", "--bin", "report", cwd=package)

    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == "I am the report\n"
    assert (package / "build" / "debug" / "report").is_file()


def test_a_declared_binary_in_src_is_not_a_source_of_the_library(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    _write(package, "src/report.cpp", _main("I am the report"))
    _add_to_manifest(
        package, '\n[[bin]]\nname = "report"\npath = "src/report.cpp"\n'
    )

    # With the main of report in the library, hello would have two mains.
    built = helpers.sacrist("build", cwd=package)

    assert built.returncode == 0, built.stderr
    debug = package / "build" / "debug"
    assert _output(debug / "report") == "I am the report\n"
    assert _output(debug / "hello") == "Hello, world!\n"
    assert not (debug / "libhello.a").exists()


def test_run_with_bin_runs_that_binary(tmp_path: pathlib.Path) -> None:
    package = _new_package(tmp_path)
    _write(package, "src/bin/client.cpp", _main("I am the client"))
    _write(package, "src/bin/server/main.cpp", _main("I am the server"))

    client = helpers.sacrist("run", "--bin", "client", cwd=package)
    server = helpers.sacrist("run", "--bin", "server", cwd=package)
    hello = helpers.sacrist("run", "--bin", "hello", cwd=package)

    assert client.returncode == 0, client.stderr
    assert client.stdout == "I am the client\n"
    assert server.returncode == 0, server.stderr
    assert server.stdout == "I am the server\n"
    assert hello.returncode == 0, hello.stderr
    assert hello.stdout == "Hello, world!\n"


def test_run_with_bin_gives_the_program_its_arguments_and_exit_code(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    _write(
        package,
        "src/bin/echo.cpp",
        "#include <iostream>\n"
        "\n"
        "int main(int argc, char** argv) {\n"
        "  for (int i = 1; i < argc; ++i) {\n"
        '    std::cout << argv[i] << "\\n";\n'
        "  }\n"
        "  return 3;\n"
        "}\n",
    )

    ran = helpers.sacrist(
        "run", "--bin", "echo", "--", "--bin", "x", cwd=package
    )

    assert ran.returncode == 3, ran.stderr
    assert ran.stdout == "--bin\nx\n"


def test_run_with_bin_given_twice_is_an_error_and_builds_nothing(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    _write(package, "src/bin/client.cpp", _main("I am the client"))

    for args in (
        ["--bin", "client", "--bin", "hello"],
        ["--bin=client", "--bin=hello"],
        ["--bin", "client", "--bin=client"],
    ):
        ran = helpers.sacrist("run", *args, cwd=package)
        assert ran.returncode == 2
        assert ran.stdout == ""
        assert ran.stderr == (
            "error: `sacrist run` can run at most one binary, but --bin was "
            "given more than once\n\n"
            "Usage: sacrist run [OPTIONS] [ARGS]...\n\n"
            "For more information, try '--help'.\n"
        )
    assert not (package / "build").exists()

    # After the first argument of the program, it is one of them.
    ran = helpers.sacrist(
        "run", "--bin", "client", "one", "--bin", "hello", cwd=package
    )
    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == "I am the client\n"


def test_run_with_an_unknown_bin_fails_and_lists_the_binaries(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    _write(package, "src/bin/client.cpp", _main("I am the client"))
    _write(package, "src/bin/server/main.cpp", _main("I am the server"))

    ran = helpers.sacrist("run", "--bin", "cilent", cwd=package)

    assert ran.returncode != 0
    assert ran.stdout == ""
    assert "Traceback" not in ran.stderr
    error = ran.stderr.strip().splitlines()[-1]
    assert error.startswith("error: ")
    assert "cilent" in error
    assert "client, hello, server" in error


def test_run_with_several_binaries_and_no_bin_fails_and_lists_them(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    _write(package, "src/bin/client.cpp", _main("I am the client"))
    _write(package, "src/bin/server/main.cpp", _main("I am the server"))

    ran = helpers.sacrist("run", cwd=package)

    assert ran.returncode != 0
    assert ran.stdout == ""
    assert "Traceback" not in ran.stderr
    error = ran.stderr.strip().splitlines()[-1]
    assert error.startswith("error: ")
    assert "--bin" in error
    assert "client, hello, server" in error


def test_run_with_one_binary_runs_it_whatever_its_name(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    (package / "src" / "main.cpp").unlink()
    _write(package, "src/bin/client.cpp", _main("I am the client"))

    ran = helpers.sacrist("run", cwd=package)

    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == "I am the client\n"


def test_two_binaries_with_the_same_name_are_an_error(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    _write(package, "src/bin/client.cpp", _main("I am the file"))
    _write(package, "src/bin/client/main.cpp", _main("I am the directory"))

    built = helpers.sacrist("build", cwd=package)

    assert built.returncode != 0
    assert "Traceback" not in built.stderr
    error = built.stderr.strip().splitlines()[-1]
    assert error.startswith("error: ")
    assert "client" in error
    assert "src/bin/client.cpp" in error
    assert "src/bin/client/main.cpp" in error
    assert not (package / "build" / "debug" / "client").exists()


def test_a_binary_in_src_bin_named_as_the_package_clashes_with_main(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    _write(package, "src/bin/hello.cpp", _main("I am another hello"))

    built = helpers.sacrist("build", cwd=package)

    assert built.returncode != 0
    error = built.stderr.strip().splitlines()[-1]
    assert error.startswith("error: ")
    assert "src/main.cpp" in error
    assert "src/bin/hello.cpp" in error


def test_a_declared_binary_named_as_another_is_an_error(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    _write(package, "src/bin/client.cpp", _main("I am the client"))
    _write(package, "tools/client.cpp", _main("I am the other client"))
    _add_to_manifest(
        package, '\n[[bin]]\nname = "client"\npath = "tools/client.cpp"\n'
    )

    built = helpers.sacrist("build", cwd=package)

    assert built.returncode != 0
    error = built.stderr.strip().splitlines()[-1]
    assert error.startswith("error: ")
    assert error.endswith(
        'sacrist.toml: [[bin]] #1: name is "client", which is the name of '
        "the binary in src/bin/client.cpp too"
    )


def test_a_binary_does_not_stay_after_its_source_is_removed(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    _write(package, "src/bin/client.cpp", _main("I am the client"))
    assert helpers.sacrist("build", cwd=package).returncode == 0
    debug = package / "build" / "debug"
    assert (debug / "client").is_file()
    (package / "src" / "bin" / "client.cpp").unlink()

    built = helpers.sacrist("build", cwd=package)

    assert built.returncode == 0, built.stderr
    assert not (debug / "client").exists()
    assert (debug / "hello").is_file()


def test_a_mistake_in_a_bin_table_is_refused(tmp_path: pathlib.Path) -> None:
    mistakes = {
        'bin = "tools/report.cpp"\n': "bin",
        '[[bin]]\npath = "tools/report.cpp"\n': "name",
        '[[bin]]\nname = "report"\n': "path is missing",
        '[[bin]]\nname = "my report"\npath = "tools/report.cpp"\n': "my report",
        '[[bin]]\nname = "report"\npath = "tools/missing.cpp"\n': (
            "tools/missing.cpp"
        ),
        '[[bin]]\nname = "report"\npath = "tools/a;b.cpp"\n': "';'",
    }
    for index, (text, mention) in enumerate(mistakes.items()):
        package = _new_package(tmp_path, f"hello{index}")
        _write(package, "tools/report.cpp", _main("I am the report"))
        _write(package, "tools/a;b.cpp", _main("I am the report"))
        (package / "sacrist.toml").write_text(
            f'{text}\n[package]\nname = "hello{index}"\n', encoding="utf-8"
        )

        built = helpers.sacrist("build", cwd=package)

        assert built.returncode != 0, text
        assert "Traceback" not in built.stderr, text
        error = built.stderr.strip().splitlines()
        assert len(error) == 1, text
        assert error[0].startswith("error: "), text
        assert mention in error[0], text


def test_a_file_in_src_bin_whose_name_cannot_name_a_binary_is_refused(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    _write(package, "src/bin/my tool.cpp", _main("I am the tool"))

    built = helpers.sacrist("build", cwd=package)

    assert built.returncode != 0
    error = built.stderr.strip().splitlines()[-1]
    assert error.startswith("error: ")
    assert "src/bin/my tool.cpp" in error


def test_a_source_of_a_binary_with_a_path_cmake_cannot_carry_is_refused(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    _write(package, "src/bin/server/main.cpp", _main("I am the server"))
    _write(package, "src/bin/server/a;b.cpp", "")

    built = helpers.sacrist("build", cwd=package)

    assert built.returncode != 0
    error = built.stderr.strip().splitlines()[-1]
    assert error.startswith("error: ")
    assert "src/bin/server/a;b.cpp" in error
    assert "';'" in error


def test_a_package_with_binaries_in_src_bin_alone_builds(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    (package / "src" / "main.cpp").unlink()
    _write(package, "src/bin/client.cpp", _main("I am the client"))

    built = helpers.sacrist("build", cwd=package)

    assert built.returncode == 0, built.stderr
    debug = package / "build" / "debug"
    assert _output(debug / "client") == "I am the client\n"
    assert not (debug / "hello").exists()


def test_a_bin_table_with_the_path_of_a_found_binary_gives_it_its_name(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    _write(package, "src/bin/server/main.cpp", _SERVER_MAIN)
    _write(package, "src/bin/server/port.h", _SERVER_PORT_H)
    _write(package, "src/bin/server/port.cpp", _SERVER_PORT_CC)
    _add_to_manifest(
        package,
        '\n[[bin]]\nname = "hello-cli"\npath = "src/main.cpp"\n'
        '\n[[bin]]\nname = "hellod"\npath = "src/bin/server/main.cpp"\n',
    )

    built = helpers.sacrist("build", cwd=package)

    assert built.returncode == 0, built.stderr
    debug = package / "build" / "debug"
    assert _output(debug / "hello-cli") == "Hello, world!\n"
    assert _output(debug / "hellod") == "server on port 8080\n"
    assert not (debug / "hello").exists()
    assert not (debug / "server").exists()


def test_a_c_source_in_src_bin_becomes_a_binary(tmp_path: pathlib.Path) -> None:
    package = _new_package(tmp_path)
    _write(
        package,
        "src/bin/plain.c",
        "#include <stdio.h>\n"
        "\n"
        "int main(void) {\n"
        '  puts("I am written in C");\n'
        "  return 0;\n"
        "}\n",
    )

    ran = helpers.sacrist("run", "--bin", "plain", cwd=package)

    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == "I am written in C\n"


def test_tests_and_hidden_files_in_src_bin_are_not_binaries(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    _write(package, "src/bin/client.cpp", _main("I am the client"))
    _write(package, "src/bin/client_test.cpp", "this is not C++\n")
    _write(package, "src/bin/.draft.cpp", "this is not C++\n")
    _write(package, "src/bin/notes.txt", "this is not C++\n")

    ran = helpers.sacrist("run", "--bin", "cilent", cwd=package)

    assert ran.returncode != 0
    assert "(available: client, hello)" in ran.stderr


def test_run_in_a_package_with_no_binary_says_where_binaries_go(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    (package / "src" / "main.cpp").unlink()
    _write(package, "src/greeting.cpp", _GREETING_CC)
    _write(package, "include/hello/greeting.h", _GREETING_H)

    ran = helpers.sacrist("run", cwd=package)

    assert ran.returncode != 0
    error = ran.stderr.strip().splitlines()[-1]
    assert error.startswith("error: ")
    assert "no binary" in error
    assert "src/main.cpp" in error
    assert "src/bin/" in error
    assert "[[bin]]" in error


def _record(package: pathlib.Path) -> pathlib.Path:
    """Returns the file that lists what the last build produced."""
    return package / "build" / "debug" / ".cmake" / "outputs"


def test_the_record_of_outputs_never_removes_a_file_outside_the_output(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    assert helpers.sacrist("build", cwd=package).returncode == 0
    debug = package / "build" / "debug"
    above = package / "precious.txt"
    elsewhere = tmp_path / "elsewhere.txt"
    below = debug / ".cmake" / "kept.txt"
    for file in (above, elsewhere, below):
        file.write_text("keep me\n", encoding="utf-8")
    _record(package).write_text(
        f"../../precious.txt\n{elsewhere}\n.cmake/kept.txt\nhello\n",
        encoding="utf-8",
    )

    built = helpers.sacrist("build", cwd=package)

    assert built.returncode == 0, built.stderr
    assert above.is_file()
    assert elsewhere.is_file()
    assert below.is_file()
    assert (debug / "hello").is_file()


def test_a_record_of_outputs_with_lines_that_name_no_file_is_harmless(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    _write(package, "src/bin/client.cpp", _main("I am the client"))
    assert helpers.sacrist("build", cwd=package).returncode == 0
    debug = package / "build" / "debug"
    (debug / "notes").mkdir()
    (package / "src" / "bin" / "client.cpp").unlink()
    _record(package).write_text(
        "\n.\n..\n.cmake\nnotes\nmissing\nclient\nhello\n", encoding="utf-8"
    )

    built = helpers.sacrist("build", cwd=package)

    assert built.returncode == 0, built.stderr
    assert (debug / "notes").is_dir()
    assert (debug / ".cmake").is_dir()
    # The lines that do name a stale output still count.
    assert not (debug / "client").exists()
    assert (debug / "hello").is_file()


def test_the_record_of_outputs_does_not_remove_a_link(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    assert helpers.sacrist("build", cwd=package).returncode == 0
    debug = package / "build" / "debug"
    target = tmp_path / "target.txt"
    target.write_text("keep me\n", encoding="utf-8")
    (debug / "link").symlink_to(target)
    _record(package).write_text("link\nhello\n", encoding="utf-8")

    built = helpers.sacrist("build", cwd=package)

    assert built.returncode == 0, built.stderr
    assert (debug / "link").is_symlink()
    assert target.is_file()


def test_a_record_of_outputs_that_cannot_be_read_counts_as_empty(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    assert helpers.sacrist("build", cwd=package).returncode == 0
    _record(package).write_bytes(b"\xff\xfe\x00hello\n")

    built = helpers.sacrist("build", cwd=package)

    assert built.returncode == 0, built.stderr
    assert "Traceback" not in built.stderr
    assert (package / "build" / "debug" / "hello").is_file()
    assert _record(package).read_text(encoding="utf-8") == "hello\n"


def test_two_bin_tables_with_the_same_path_are_an_error(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    _write(package, "tools/report.cpp", _main("I am the report"))
    _add_to_manifest(
        package,
        '\n[[bin]]\nname = "first"\npath = "tools/report.cpp"\n'
        '\n[[bin]]\nname = "second"\npath = "tools/../tools/report.cpp"\n',
    )

    built = helpers.sacrist("build", cwd=package)

    assert built.returncode != 0
    assert "Traceback" not in built.stderr
    error = built.stderr.strip().splitlines()[-1]
    assert error.startswith("error: ")
    assert error.endswith(
        'sacrist.toml: [[bin]] #2: path is "tools/../tools/report.cpp", '
        "which is the path of [[bin]] #1 too"
    )
    debug = package / "build" / "debug"
    assert not (debug / "first").exists()
    assert not (debug / "second").exists()


def test_a_hidden_directory_is_skipped_at_any_depth_of_a_directory_binary(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    _write(package, "src/bin/tool/main.cpp", _main("I am the tool"))
    _write(package, "src/bin/tool/.hidden/bin/x.cpp", "this is not C++\n")
    _write(package, "src/bin/tool/.hidden/y.cpp", "this is not C++\n")

    ran = helpers.sacrist("run", "--bin", "tool", cwd=package)

    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == "I am the tool\n"


def test_a_bin_table_gives_a_valid_name_to_a_file_that_has_none(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    _write(package, "src/bin/2fast.cpp", _main("I am fast"))
    _add_to_manifest(
        package, '\n[[bin]]\nname = "fast"\npath = "src/bin/2fast.cpp"\n'
    )

    ran = helpers.sacrist("run", "--bin", "fast", cwd=package)

    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == "I am fast\n"
    assert not (package / "build" / "debug" / "2fast").exists()


def test_a_bin_table_with_a_path_that_is_no_source_is_refused(
    tmp_path: pathlib.Path,
) -> None:
    outside = tmp_path / "outside.cpp"
    outside.write_text(_main("I am outside"), encoding="utf-8")
    cases = {
        "tools": ["tools", "is a directory"],
        "tools/report.h": ["tools/report.h", ".cpp, .cc, .cxx", ".c"],
        "../outside.cpp": ["../outside.cpp", "outside the package"],
        str(outside): [str(outside), "outside the package"],
    }
    for index, (path, mentions) in enumerate(cases.items()):
        package = _new_package(tmp_path, f"hello{index}")
        _write(package, "tools/report.h", "int main() { return 0; }\n")
        _add_to_manifest(
            package, f'\n[[bin]]\nname = "report"\npath = "{path}"\n'
        )

        built = helpers.sacrist("build", cwd=package)

        assert built.returncode != 0, path
        assert "Traceback" not in built.stderr, path
        lines = built.stderr.strip().splitlines()
        assert len(lines) == 1, (path, built.stderr)
        assert lines[0].startswith("error: "), path
        assert "does not exist" not in lines[0], path
        for mention in mentions:
            assert mention in lines[0], (path, lines[0])
        assert not (package / "build" / "debug" / "report").exists(), path


# The main of a binary that says its name and how it was built. It names the
# standard library that is not the default one.
_BUILD_MAIN = """\
#include <iostream>

int main() {{
  std::cout << "{name}"
#ifdef NDEBUG
            << " ndebug"
#endif
#ifdef __OPTIMIZE__
            << " optimized"
#endif
#ifdef _LIBCPP_VERSION
            << " libc++"
#endif
            << " " << __FILE__ << "\\n";
  return 0;
}}
"""


def _build_package(tmp_path: pathlib.Path) -> pathlib.Path:
    """Creates a package of four binaries that say how they were built.

    Returns:
        Its root.
    """
    package = _new_package(tmp_path)
    helpers.write_main(package, _BUILD_MAIN.format(name="hello"))
    _write(package, "src/bin/client.cpp", _BUILD_MAIN.format(name="client"))
    _write(
        package, "src/bin/server/main.cpp", _BUILD_MAIN.format(name="server")
    )
    _write(package, "tools/report.cpp", _BUILD_MAIN.format(name="report"))
    _add_to_manifest(
        package, '\n[[bin]]\nname = "report"\npath = "tools/report.cpp"\n'
    )
    return package


def test_every_binary_is_built_in_release_with_the_flags_of_the_profile(
    tmp_path: pathlib.Path,
) -> None:
    package = _build_package(tmp_path)

    built = helpers.sacrist("build", "--release", cwd=package)

    assert built.returncode == 0, built.stderr
    release = package / "build" / "release"
    assert _output(release / "hello") == (
        "hello ndebug optimized src/main.cpp\n"
    )
    assert _output(release / "client") == (
        "client ndebug optimized src/bin/client.cpp\n"
    )
    assert _output(release / "server") == (
        "server ndebug optimized src/bin/server/main.cpp\n"
    )
    assert _output(release / "report") == (
        "report ndebug optimized tools/report.cpp\n"
    )
    assert not (package / "build" / "debug").exists()


def test_every_binary_gets_the_path_flags_in_debug(
    tmp_path: pathlib.Path,
) -> None:
    package = _build_package(tmp_path)

    built = helpers.sacrist("build", cwd=package)

    assert built.returncode == 0, built.stderr
    debug = package / "build" / "debug"
    assert _output(debug / "hello") == "hello src/main.cpp\n"
    assert _output(debug / "client") == "client src/bin/client.cpp\n"
    assert _output(debug / "server") == "server src/bin/server/main.cpp\n"
    assert _output(debug / "report") == "report tools/report.cpp\n"


def test_every_binary_is_built_with_the_standard_library_of_the_manifest(
    tmp_path: pathlib.Path,
) -> None:
    package = _build_package(tmp_path)
    manifest = package / "sacrist.toml"
    manifest.write_text(
        manifest.read_text(encoding="utf-8").replace(
            "[package]\n", '[package]\nstdlib = "libc++"\n'
        ),
        encoding="utf-8",
    )

    built = helpers.sacrist("build", cwd=package)

    assert built.returncode == 0, built.stderr
    debug = package / "build" / "debug"
    assert _output(debug / "hello") == "hello libc++ src/main.cpp\n"
    assert _output(debug / "client") == "client libc++ src/bin/client.cpp\n"
    assert _output(debug / "server") == (
        "server libc++ src/bin/server/main.cpp\n"
    )
    assert _output(debug / "report") == "report libc++ tools/report.cpp\n"


def test_the_lints_apply_to_the_sources_of_every_binary(
    tmp_path: pathlib.Path,
) -> None:
    unused = "int main() {\n  int unused = 0;\n  return 0;\n}\n"
    # The strict preset makes a warning an error.
    package = _new_package(tmp_path, preset="strict")
    _write(package, "src/bin/client.cpp", unused)
    _write(package, "src/bin/server/main.cpp", unused)
    _write(package, "tools/report.cpp", unused)
    _add_to_manifest(
        package, '\n[[bin]]\nname = "report"\npath = "tools/report.cpp"\n'
    )

    built = helpers.sacrist("build", cwd=package)

    assert built.returncode != 0
    assert "-Wunused-variable" in built.stderr
    # Ninja goes on with the other binaries after the first one fails.
    for source in ("bin/client.cpp", "bin/server/main.cpp", "report.cpp"):
        assert f"{source}:2:" in built.stderr, source


def test_run_with_release_and_bin_runs_that_binary_built_in_release(
    tmp_path: pathlib.Path,
) -> None:
    package = _build_package(tmp_path)

    ran = helpers.sacrist("run", "--release", "--bin", "client", cwd=package)
    swapped = helpers.sacrist(
        "run", "--bin", "server", "--release", cwd=package
    )

    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == "client ndebug optimized src/bin/client.cpp\n"
    assert swapped.returncode == 0, swapped.stderr
    assert swapped.stdout == (
        "server ndebug optimized src/bin/server/main.cpp\n"
    )
    assert (package / "build" / "release" / "client").is_file()
    assert not (package / "build" / "debug").exists()


def test_run_with_release_and_several_binaries_still_needs_bin(
    tmp_path: pathlib.Path,
) -> None:
    package = _build_package(tmp_path)

    ran = helpers.sacrist("run", "--release", cwd=package)

    assert ran.returncode != 0
    assert "(available: client, hello, report, server)" in ran.stderr
    assert not (package / "build").exists()


def test_a_removed_binary_leaves_the_profile_that_is_built_and_no_other(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    _write(package, "src/bin/client.cpp", _main("I am the client"))
    assert helpers.sacrist("build", cwd=package).returncode == 0
    assert helpers.sacrist("build", "--release", cwd=package).returncode == 0
    debug = package / "build" / "debug"
    release = package / "build" / "release"
    assert (debug / "client").is_file()
    assert (release / "client").is_file()
    assert (release / ".cmake" / "outputs").read_text(encoding="utf-8") == (
        "client\nhello\n"
    )
    (package / "src" / "bin" / "client.cpp").unlink()

    built = helpers.sacrist("build", "--release", cwd=package)

    assert built.returncode == 0, built.stderr
    assert not (release / "client").exists()
    assert (release / "hello").is_file()
    assert (debug / "client").is_file()
    assert (debug / "hello").is_file()


def _bin_table(name: str, path: str | None = None) -> str:
    """Returns a `[[bin]]` table, without a `path` unless one is given."""
    table = f'\n[[bin]]\nname = "{name}"\n'
    return table if path is None else f'{table}path = "{path}"\n'


def _error(result: subprocess.CompletedProcess[str]) -> str:
    """Returns the only mistake of a manifest that a command reported."""
    assert result.returncode == 1, result.stdout
    assert "Traceback" not in result.stderr
    lines = result.stderr.splitlines()
    assert len(lines) == 1, result.stderr
    assert lines[0].startswith("error: ")
    return lines[0].partition("sacrist.toml: ")[2]


def test_a_bin_table_without_a_path_is_the_binary_found_by_its_name(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    _write(package, "src/bin/client.cpp", _main("I am the client"))
    _write(package, "src/bin/admin-tool.cc", _main("I am the admin tool"))
    _write(package, "src/bin/third.cxx", _main("I am the third"))
    _write(package, "src/bin/plain.c", "int main(void) { return 0; }\n")
    _write(package, "src/bin/server/main.cpp", _SERVER_MAIN)
    _write(package, "src/bin/server/port.h", _SERVER_PORT_H)
    _write(package, "src/bin/server/port.cpp", _SERVER_PORT_CC)
    names = ("server", "plain", "client", "admin-tool", "third", "hello")
    _add_to_manifest(package, "".join(map(_bin_table, names)))

    built = helpers.sacrist("build", cwd=package)

    assert built.returncode == 0, built.stderr
    debug = package / "build" / "debug"
    assert _output(debug / "client") == "I am the client\n"
    assert _output(debug / "admin-tool") == "I am the admin tool\n"
    assert _output(debug / "third") == "I am the third\n"
    assert _output(debug / "plain") == ""
    # The binary of a directory has its other sources and its headers.
    assert _output(debug / "server") == "server on port 8080\n"
    assert _output(debug / "hello") == "Hello, world!\n"


def test_a_bin_table_without_a_path_changes_nothing_in_the_package(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    _write(package, "src/bin/client.cpp", _main("I am the client"))
    _write(package, "src/bin/server/main.cpp", _main("I am the server"))
    assert helpers.sacrist("build", cwd=package).returncode == 0
    debug = package / "build" / "debug"
    before = {path.name: path.stat().st_mtime_ns for path in debug.iterdir()}
    _add_to_manifest(
        package,
        _bin_table("client") + _bin_table("server") + _bin_table("hello"),
    )

    built = helpers.sacrist("build", cwd=package)
    ran = helpers.sacrist("run", cwd=package)

    assert built.returncode == 0, built.stderr
    # Nothing was linked again, and there is nothing new.
    after = {path.name: path.stat().st_mtime_ns for path in debug.iterdir()}
    for name in ("client", "server", "hello"):
        assert after[name] == before[name], name
    assert after.keys() == before.keys()
    assert "(available: client, hello, server)" in ran.stderr


def test_a_bin_table_without_a_path_and_with_no_source_lists_where_it_looked(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    # None of these is a binary with the name.
    _write(package, "src/bin/client/client.cpp", _main("No main.cpp"))
    _write(package, "src/bin/client/main.cc", _main("No main.cpp"))
    _write(package, "src/bin/.client.cpp", _main("Hidden"))
    _write(package, "src/bin/client.h", "#pragma once\n")
    _write(package, "src/client.cpp", "")
    _add_to_manifest(package, _bin_table("client"))

    error = _error(helpers.sacrist("build", cwd=package))

    assert error == (
        '[[bin]] #1: path is missing, and there is no source for "client": '
        'sacrist looked for "src/bin/client.cpp", "src/bin/client.cc", '
        '"src/bin/client.cxx", "src/bin/client.c" and '
        '"src/bin/client/main.cpp"'
    )
    assert not (package / "build").exists()


def test_a_bin_table_named_as_the_package_looks_for_main_too(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    (package / "src" / "main.cpp").unlink()
    _add_to_manifest(package, _bin_table("hello"))

    missing = _error(helpers.sacrist("build", cwd=package))
    _write(package, "src/bin/hello.cpp", _main("I am in src/bin/"))
    ran = helpers.sacrist("run", cwd=package)

    assert missing == (
        '[[bin]] #1: path is missing, and there is no source for "hello": '
        'sacrist looked for "src/main.cpp", "src/bin/hello.cpp", '
        '"src/bin/hello.cc", "src/bin/hello.cxx", "src/bin/hello.c" and '
        '"src/bin/hello/main.cpp"'
    )
    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == "I am in src/bin/\n"


def test_a_bin_table_waits_for_a_right_name_of_the_package(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    manifest = package / "sacrist.toml"
    text = manifest.read_text(encoding="utf-8")
    manifest.write_text(
        text.replace('name = "hello"', 'name = "he llo"') + _bin_table("hello"),
        encoding="utf-8",
    )

    built = helpers.sacrist("build", cwd=package)

    # With the name corrected, the table is that of src/main.cpp.
    assert built.returncode == 1
    assert "[package]" in built.stderr
    assert "[[bin]]" not in built.stderr


def test_a_bin_table_without_a_path_needs_the_exact_name(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    _write(package, "src/bin/admin_tool.cpp", _main("I am the admin tool"))
    _add_to_manifest(package, _bin_table("admin-tool"))

    error = _error(helpers.sacrist("build", cwd=package))

    assert 'there is no source for "admin-tool"' in error


def test_a_bin_table_without_a_path_does_not_take_a_test(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    _write(package, "src/bin/client_test.cpp", _main("I am a test"))
    _add_to_manifest(package, _bin_table("client_test"))

    error = _error(helpers.sacrist("build", cwd=package))

    # The file is there, so the error does not say that it is not.
    assert error == (
        "[[bin]] #1: path is missing, and there is no source for "
        '"client_test": sacrist looked for "src/bin/client_test/main.cpp", '
        "and a file whose name ends in _test is a test"
    )


def test_a_package_named_as_a_test_has_main_as_its_binary(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path, "my_test")
    _add_to_manifest(package, _bin_table("my_test"))

    ran = helpers.sacrist("run", cwd=package)
    (package / "src" / "main.cpp").unlink()
    error = _error(helpers.sacrist("build", cwd=package))

    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == "Hello, world!\n"
    assert error.endswith(
        'sacrist looked for "src/main.cpp" and "src/bin/my_test/main.cpp", '
        "and a file whose name ends in _test is a test"
    )


def test_a_bin_table_without_a_path_and_with_several_sources_lists_them(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    _write(package, "src/bin/client.cpp", _main("I am the file"))
    _write(package, "src/bin/client.cc", _main("I am the other file"))
    _write(package, "src/bin/client/main.cpp", _main("I am the directory"))
    _write(package, "src/bin/hello.cpp", _main("I am another hello"))
    _add_to_manifest(package, _bin_table("client") + _bin_table("hello"))

    built = helpers.sacrist("build", cwd=package)

    assert built.returncode == 1
    lines = built.stderr.splitlines()
    assert [line.partition("sacrist.toml: ")[2] for line in lines] == [
        (
            '[[bin]] #1: name is "client", which is the name of 3 binaries: '
            "src/bin/client.cc, src/bin/client.cpp and "
            "src/bin/client/main.cpp. Rename all but one of them"
        ),
        (
            '[[bin]] #2: name is "hello", which is the name of 2 binaries: '
            "src/bin/hello.cpp and src/main.cpp. Rename all but one of them"
        ),
    ]
    assert not (package / "build").exists()


def test_a_bin_table_without_a_path_does_not_take_the_source_of_another(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    _write(package, "src/bin/client.cpp", _main("I am the client"))
    manifest = package / "sacrist.toml"
    text = manifest.read_text(encoding="utf-8")
    named = _bin_table("client")
    renamed = _bin_table("viewer", "src/bin/client.cpp")

    # The order of the tables does not matter.
    for tables, mistaken, other in (
        (named + renamed, 1, 2),
        (renamed + named, 2, 1),
    ):
        manifest.write_text(text + tables, encoding="utf-8")

        error = _error(helpers.sacrist("build", cwd=package))

        assert error == (
            f"[[bin]] #{mistaken}: path is missing, and the source for "
            '"client", src/bin/client.cpp, is the path of '
            f"[[bin]] #{other}"
        )


def test_a_bin_table_without_a_path_gets_the_source_that_another_leaves(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    _write(package, "src/bin/client.cpp", _main("I am the file"))
    _write(package, "src/bin/client/main.cpp", _main("I am the directory"))
    _add_to_manifest(
        package,
        _bin_table("client") + _bin_table("viewer", "src/bin/client/main.cpp"),
    )

    built = helpers.sacrist("build", cwd=package)

    assert built.returncode == 0, built.stderr
    debug = package / "build" / "debug"
    assert _output(debug / "client") == "I am the file\n"
    assert _output(debug / "viewer") == "I am the directory\n"


def test_two_bin_tables_without_a_path_and_with_one_name_are_an_error(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    _write(package, "src/bin/client.cpp", _main("I am the client"))
    _write(package, "tools/client.cpp", _main("I am the other client"))
    manifest = package / "sacrist.toml"
    text = manifest.read_text(encoding="utf-8")

    for path in (None, "src/bin/client.cpp", "tools/client.cpp"):
        manifest.write_text(
            text + _bin_table("client", path) + _bin_table("client"),
            encoding="utf-8",
        )

        error = _error(helpers.sacrist("build", cwd=package))

        assert error == (
            '[[bin]] #2: name is "client", which is the name of [[bin]] #1 too'
        ), path


def test_a_bin_table_without_a_path_does_not_name_a_file_with_a_bad_name(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    _write(package, "src/bin/my tool.cpp", _main("I am the tool"))
    _add_to_manifest(package, _bin_table("my-tool"))

    error = _error(helpers.sacrist("build", cwd=package))

    assert 'there is no source for "my-tool"' in error
