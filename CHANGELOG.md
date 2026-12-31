# Changelog

All notable changes to sacrist are recorded in this file. The format is based on
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the versions follow
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- `sacrist new <path>` creates a package with a manifest, a `src/main.cpp` and a
  `.gitignore`. It refuses to overwrite an existing path.
- `sacrist build` generates a CMake project in `build/dev` and has CMake and
  Ninja build the package's binary with Clang, in the `dev` profile.
- `sacrist run` builds the package and runs its binary. Arguments after `--` go
  to the program, and its exit code is returned.
- `build` and `run` work from the package root and from any directory below it.
- Installation from the repository with `uv tool install` and `pipx install`.
