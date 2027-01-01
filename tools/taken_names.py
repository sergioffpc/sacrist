"""Lists the names that the namespace of a new package cannot have.

They are the keywords of C++, and what the headers that a new package includes
declare in the global namespace, define as a macro or cannot be read with. What
`FORMS` of `sacrist.namespaces` says by its form is left out: the rest is the
list there.

Usage: `uv run python tools/taken_names.py <arguments of Clang>`, where the
arguments make it find GoogleTest and Google Benchmark. They may choose another
target too, as the headers of the system are not the same in each.
"""

import re
import subprocess
import sys

from sacrist import namespaces

_HEADERS = """\
#include <benchmark/benchmark.h>
#include <gtest/gtest.h>

#include <iostream>
#include <string>
#include <string_view>
"""

# Those of C++26, with the alternative tokens.
_KEYWORDS = """
alignas alignof and and_eq asm auto bitand bitor bool break case catch char
char16_t char32_t char8_t class co_await co_return co_yield compl concept const
const_cast consteval constexpr constinit continue contract_assert decltype
default delete do double dynamic_cast else enum explicit export extern false
float for friend goto if inline int long mutable namespace new noexcept not
not_eq nullptr operator or or_eq private protected public register
reinterpret_cast requires return short signed sizeof static static_assert
static_cast struct switch template this thread_local throw true try typedef
typeid typename union unsigned using virtual void volatile wchar_t while xor
xor_eq
"""


def _clang(*args: str, source: str) -> subprocess.CompletedProcess[str]:
    """Runs Clang on a C++ source that it reads from stdin.

    Args:
        *args: The arguments of Clang.
        source: The source.

    Returns:
        The finished process, with what it printed.
    """
    return subprocess.run(
        ["clang++", "-x", "c++", *args, "-"],
        input=source,
        check=False,
        capture_output=True,
        text=True,
    )


def _preprocessed(*args: str) -> str:
    """Returns what the preprocessor makes of the headers.

    Raises:
        SystemExit: Clang does not find one of them.
    """
    finished = _clang("-E", *args, source=_HEADERS)
    if finished.returncode:
        raise SystemExit(finished.stderr)
    return finished.stdout


def _taken(*args: str) -> set[str]:
    """Returns the names that are taken with some arguments of Clang.

    Args:
        *args: The arguments, without the standard.
    """
    # The GNU extensions add macros such as `linux`. A package has none, but
    # its name may be there for other programs.
    defined = _preprocessed("-dM", "-std=gnu++26", *args)
    macros = set(re.findall(r"^#define ([A-Za-z]\w*)", defined, re.MULTILINE))
    found = re.findall(
        r"\b[A-Za-z]\w*", _preprocessed("-P", "-std=c++26", *args)
    )
    # Nothing else can have the name of a template, not even an overloaded
    # function. The error has the name in place of that of the file.
    tried = "".join(
        f'#line 1 "{name}"\ntemplate <int> struct {name};\n'
        for name in sorted({*found, *_KEYWORDS.split()} - macros)
    )
    errors = _clang(
        "-fsyntax-only",
        "-ferror-limit=0",
        "-std=c++26",
        *args,
        source=_HEADERS + tried,
    ).stderr
    refused = re.findall(r"^(\w+):1:\d+: error: ", errors, re.MULTILINE)
    taken = macros | set(refused)
    # A header may also use a name of `std` without saying so, and then find the
    # namespace that comes before it.
    spaces = "".join(
        f"namespace {name} {{}}\n"
        for name in sorted(set(found) - taken)
        if not namespaces.FORMS.fullmatch(name)
    )
    errors = _clang(
        "-fsyntax-only",
        "-ferror-limit=0",
        "-std=c++26",
        *args,
        source=spaces + _HEADERS,
    ).stderr
    return taken | set(re.findall(r"unexpected namespace name '(\w+)'", errors))


def main() -> None:
    """Prints the names, one in each line, in alphabetical order."""
    names = set().union(
        *(
            _taken(f"-stdlib={stdlib}", *sys.argv[1:])
            for stdlib in ("libstdc++", "libc++")
        )
    )
    for name in sorted(names):
        if not namespaces.FORMS.fullmatch(name):
            print(name)


if __name__ == "__main__":
    main()
