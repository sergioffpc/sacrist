# PROTOTYPE: isolated builds joined by a dependency provider

Throwaway code for [issue #1](https://github.com/sergioffpc/sacrist/issues/1). It
stays on its branch and is not merged into `develop`.

**Question:** can third-party libraries be built on their own and joined by a
CMake dependency provider? **Answer:** yes, for Abseil, RE2 and GoogleTest, with
CMake 3.25.0 and 4.2.3.

Run it inside the devcontainer. It takes about half a minute and writes only to
`build/`:

```sh
./run.sh
CMAKE="uvx cmake@3.25" WORK=work-3.25 ./run.sh
```

- `provider.cmake`: the provider.
- `run.sh`: builds everything and checks the acceptance criteria.
- `consumer/`: the test program that uses the three libraries.
- `cases/`: small projects, one per kind of request.

## Findings

- **Optional requests:** setting `<name>_FOUND` to false does not answer a
  request, because CMake then searches the machine. It also reads
  `CMAKE_DISABLE_FIND_PACKAGE_<name>` before it calls the provider. What works is
  a config file in `CMAKE_FIND_PACKAGE_REDIRECTS_DIR` that reports "not found".
  Without `QUIET`, CMake prints a warning for each of these requests.
- **CMake's own modules:** they go through the provider like any other package.
  With `Threads` undeclared, Abseil and RE2 stop. GoogleTest only asks for it as
  optional: CMake prints a "not found" warning and GoogleTest builds with
  `GTEST_HAS_PTHREAD=0`, while its headers still tell the consumer that it is
  thread-safe. The consumer builds and its tests pass, without any sign of the
  mismatch.
- **Nested requests:** the `find_dependency` calls in the config files of the
  built copies also reach the provider. `Threads` is therefore needed by the
  consumer too, not only by the libraries.
- **Other copies:** `HINTS`, `PATHS` or a preset `<name>_DIR` in the project would
  win over the built copy, so the provider has to drop them.
- **`FetchContent`:** a declared request can use the installed copy, but only
  its exported names exist: `GTest::gtest_main` does, `gtest_main` does not.

## Not covered

- Requests that never reach the provider: `FetchContent_Populate` called
  directly, `FETCHCONTENT_SOURCE_DIR_<NAME>`, and a `find_package` before the first
  `project()`.
- arm64, and any library that needs a recipe.
