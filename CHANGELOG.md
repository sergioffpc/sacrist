## v0.2.0 (2027-01-01)

### Added

- show the space of the cache and delete what is not used with cache, and delete the build directory with clean
- build a library without a CMake package with a recipe, cmake/<name>.cmake
- use the default branch of a git dependency that names no tag, rev or branch
- build the dependencies of a strict package hardened, and let them do what C++ defines, such as an unsigned overflow
- say how to solve a name that several binaries have
- leave out the path of a [[bin]] whose source is in src/main.cpp or src/bin/
- show the help in sections, and take -r, options before the command and arguments for the program without --
- show the commands of a build and all that they print with -v
- lock dependencies to exact commits in sacrist.lock, and refuse to change it with --locked
- choose the CMake targets of a dependency to link with targets
- build a dependency once for every project that uses it
- depend on a git library that installs a CMake package
- create a git repository with sacrist new, unless the package is inside one or --vcs none is given
- rename the `dev` profile to `debug`

### Fixed

- leave RTTI on in a strict package, so that a dynamic_cast in a dependency does not crash

## v0.1.0 (2026-12-31)

### Added

- build strict packages with libc++, without exceptions and without RTTI
- stop a strict package at undefined behaviour, with the hardening flags of each profile
- build as C++23 by default
- support Clang 22 and lld 22 only, and take the strict list from Clang 22
- report every mistake in the manifest at once, with its table, its key and what is accepted
- leave weak-vtables and thread-safety-negative out of the strict preset, and refuse everything and no-everything beside a preset
- take C sources and release builds from ccache too
- build without a ccache that is too old or does not work
- speed up builds with ccache when it is installed
- build several binaries in a package and run one with --bin
- add the strict preset, which turns on nearly every warning of Clang as an error, and have sacrist new write it
- build in release with --release, and set cxx and stdlib in the manifest
- check the toolchain before a build and report what is missing
- make the paths in the debug information relative to the package root
- refuse error switches in the warnings of [lints]
- configure the compiler warnings with the [lints] table
- keep stale outputs out of build/ and refuse unsupported source paths
- build the sources in src/ as the library of the package
- create and run a hello-world project

### Fixed

- keep the cleanup of build/dev/ inside it and refuse more [[bin]] mistakes
- refuse a cxx that is not an integer and keep the user's compile_commands.json link
- accept a relative CXX, and check the tools only when they change
- keep a package building after a move and under any name
- generate the en_US.UTF-8 locale in the devcontainer
