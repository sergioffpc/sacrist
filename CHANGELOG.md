## Unreleased

### Added

- take C sources and release builds from ccache too
- build without a ccache that is too old or does not work
- speed up builds with ccache when it is installed
- build in release with --release, and set cxx and stdlib in the manifest
- check the toolchain before a build and report what is missing
- make the paths in the debug information relative to the package root
- build several binaries in a package and run one with --bin
- refuse error switches in the warnings of [lints]
- configure the compiler warnings with the [lints] table
- keep stale outputs out of build/ and refuse unsupported source paths
- build the sources in src/ as the library of the package
- create and run a hello-world project

### Fixed

- refuse a cxx that is not an integer and keep the user's compile_commands.json link
- accept a relative CXX, and check the tools only when they change
- keep the cleanup of build/dev/ inside it and refuse more [[bin]] mistakes
- keep a package building after a move and under any name
- generate the en_US.UTF-8 locale in the devcontainer
