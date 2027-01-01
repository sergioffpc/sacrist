"""End-to-end tests of `provides`, the names of the CMake packages of a library.

The repositories are local ones, made by the tests: nothing here uses the
network.
"""

import pathlib

import helpers
import pytest

_GREET = 'greet = { git = "../greet", tag = "v1"'
_CHECK = 'check = { git = "../check"'

_ACCEPTED = "an array of the names of CMake packages, with at least one"


@pytest.mark.parametrize(
    ("dependencies", "errors"),
    [
        (
            f"{_GREET}, provides = [] }}",
            [f"[dependencies.greet]: provides is [], but must be {_ACCEPTED}"],
        ),
        (
            f'{_GREET}, provides = ["A", "A"] }}',
            ['[dependencies.greet]: provides has "A" more than once'],
        ),
        *(
            (
                f'{_GREET}, provides = ["{name}"] }}',
                [
                    (
                        f'[dependencies.greet]: provides has "{name}", but '
                        "must have the names of CMake packages, such as "
                        '"GTest"'
                    )
                ],
            )
            for name in ("", "../Greet", "a b", "a;b", "${a}", "a) b(", "-a")
        ),
        (
            (
                f'{_GREET}, provides = ["check"] }}\n\n'
                f"[dev-dependencies]\n{_CHECK} }}"
            ),
            [
                (
                    '[dependencies.greet]: provides has "check", which is the '
                    "name of [dev-dependencies.check]"
                )
            ],
        ),
        (
            (
                f'{_GREET}, provides = ["A"] }}\n\n'
                f'[dev-dependencies]\n{_CHECK}, provides = ["B", "A"] }}'
            ),
            [
                (
                    '[dev-dependencies.check]: provides has "A", which '
                    "[dependencies.greet] provides too"
                )
            ],
        ),
        # One mistake is one error, whatever else it breaks.
        (
            (
                f'{_GREET}, provides = ["check"] }}\n'
                f'{_CHECK}, provides = ["check"] }}'
            ),
            [
                (
                    '[dependencies.greet]: provides has "check", which is the '
                    "name of [dependencies.check]"
                )
            ],
        ),
        (
            (
                f'{_GREET}, provides = ["A"] }}\n\n'
                f'[dev-dependencies]\n{_GREET}, provides = ["A"] }}'
            ),
            [
                (
                    "[dev-dependencies]: greet is in [dependencies] too, which "
                    "tests and benchmarks also use: only one of them may have "
                    "it"
                )
            ],
        ),
        # The mistakes of a table come before those of the next one.
        (
            (
                f'{_GREET}, provides = ["a b"] }}\n\n'
                '[dev-dependencies]\ncheck = { provides = ["a b"] }'
            ),
            [
                (
                    '[dependencies.greet]: provides has "a b", but must have '
                    'the names of CMake packages, such as "GTest"'
                ),
                (
                    "[dev-dependencies.check]: git is missing: it must be the "
                    "URL or the path of a git repository"
                ),
                (
                    '[dev-dependencies.check]: provides has "a b", but must '
                    'have the names of CMake packages, such as "GTest"'
                ),
            ],
        ),
    ],
)
def test_a_mistake_in_provides_is_reported(
    tmp_path: pathlib.Path, dependencies: str, errors: list[str]
) -> None:
    package = helpers.new_package(tmp_path, dependencies)

    assert helpers.errors(package) == [
        f"sacrist.toml: {error}" for error in errors
    ]
    assert not list(helpers.home().iterdir())


def _greet_as(tmp_path: pathlib.Path, *names: str) -> None:
    """Creates a library whose CMake packages have other names than its own.

    Each package has a target, `<name>::greet`.

    Args:
        tmp_path: The directory to create the repository in.
        *names: The names of the packages.
    """
    start = helpers.GREET_CMAKELISTS.split("install(EXPORT")[0]
    installs = "".join(
        f"install(EXPORT greet-targets FILE {name}Config.cmake\n"
        f"  NAMESPACE {name}:: DESTINATION lib/cmake/{name})\n"
        for name in names
    )
    greet = helpers.greet(tmp_path)
    helpers.commit(greet, {"CMakeLists.txt": start + installs})
    helpers.git(greet, "tag", "--force", "v1")


def test_provides_names_the_cmake_package_of_a_library(
    tmp_path: pathlib.Path,
) -> None:
    _greet_as(tmp_path, "GreetKit")
    package = helpers.new_package(
        tmp_path,
        f'{_GREET}, provides = ["GreetKit"], targets = ["GreetKit::greet"] }}',
    )

    assert helpers.run(package) == "one\n"
    # It is found again, and nothing is built or configured.
    again = helpers.sacrist("build", cwd=package)
    assert again.stderr == "ninja: no work to do.\n"


def test_a_library_may_provide_several_cmake_packages(
    tmp_path: pathlib.Path,
) -> None:
    _greet_as(tmp_path, "GreetKit", "Greet.Extra")
    package = helpers.new_package(tmp_path, "")
    for target in ("GreetKit::greet", "Greet.Extra::greet"):
        helpers.set_dependencies(
            package,
            f'{_GREET}, provides = ["GreetKit", "Greet.Extra"], '
            f'targets = ["{target}"] }}',
        )

        assert helpers.run(package) == "one\n"


def test_the_cmake_packages_of_a_library_may_need_each_other(
    tmp_path: pathlib.Path,
) -> None:
    start, end = helpers.GREET_CMAKELISTS.split("install(EXPORT")
    end = end.replace("greet-config.cmake", "BaseConfig.cmake")
    greet = helpers.greet(tmp_path)
    helpers.commit(
        greet,
        {
            "CMakeLists.txt": f"{start}install(EXPORT{end}"
            "install(FILES KitConfig.cmake DESTINATION lib/cmake/Kit)\n",
            "KitConfig.cmake": "include(CMakeFindDependencyMacro)\n"
            "find_dependency(Base CONFIG)\n"
            "add_library(Kit::greet ALIAS greet::greet)\n",
        },
    )
    helpers.git(greet, "tag", "--force", "v1")

    # In either order, in a build directory where CMake has nothing to remember.
    for number, names in enumerate(('"Kit", "Base"', '"Base", "Kit"')):
        package = helpers.new_package(
            tmp_path,
            f'{_GREET}, provides = [{names}], targets = ["Kit::greet"] }}',
            f"hello{number}",
        )

        assert helpers.run(package) == "one\n"


def test_without_targets_the_default_one_has_the_name_of_the_dependency(
    tmp_path: pathlib.Path,
) -> None:
    _greet_as(tmp_path, "GreetKit")
    package = helpers.new_package(
        tmp_path, f'{_GREET}, provides = ["GreetKit"] }}'
    )

    assert helpers.errors(package) == [
        (
            "dependency greet: the library exports no target to link named "
            '"greet::greet": choose those to link with targets (available: '
            '"GreetKit::greet")'
        )
    ]


@pytest.mark.parametrize(
    ("provides", "missing"),
    [("", "greet"), (', provides = ["GreetKit", "Kit"]', "Kit")],
)
def test_a_cmake_package_that_is_not_there_lists_those_that_are(
    tmp_path: pathlib.Path, provides: str, missing: str
) -> None:
    _greet_as(tmp_path, "GreetKit", "Greet.Extra")
    # Files that are not of a CMake package that could be named.
    helpers.commit(
        tmp_path / "greet",
        {
            "cmake/Other-config.cmake": "",
            "cmake/a bConfig.cmake": "",
            "cmake/greet-targets.cmake": "",
            "CMakeLists.txt": (tmp_path / "greet" / "CMakeLists.txt").read_text(
                encoding="utf-8"
            )
            + "install(DIRECTORY cmake DESTINATION lib)\n",
        },
    )
    helpers.git(tmp_path / "greet", "tag", "--force", "v1")
    package = helpers.new_package(tmp_path, f"{_GREET}{provides} }}")

    # The second time, the library is built.
    for _ in range(2):
        assert helpers.errors(package) == [
            (
                "dependency greet: the library installs no CMake package named "
                f"{missing}: name those to use in provides (available: "
                '"Greet.Extra", "GreetKit")'
            )
        ]


def test_provides_is_not_for_a_library_with_a_recipe(
    tmp_path: pathlib.Path,
) -> None:
    helpers.greet(tmp_path)
    package = helpers.new_package(
        tmp_path, f'{_GREET}, provides = ["GreetKit"] }}'
    )
    helpers.write(
        package, "cmake/greet.cmake", "add_library(greet INTERFACE)\n"
    )

    assert helpers.errors(package) == [
        (
            "dependency greet: provides is for the CMake packages that a "
            "library installs, and the recipe cmake/greet.cmake makes one "
            "named greet: remove provides"
        )
    ]
