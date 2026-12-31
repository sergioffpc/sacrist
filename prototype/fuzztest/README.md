# PROTOTYPE: FuzzTest built in isolation

Throwaway code for [issue #2](https://github.com/sergioffpc/sacrist/issues/2). It
stays on its branch and is not merged into `develop`. It uses the provider of
[the prototype for issue #1](../dependency-provider/README.md).

**Question:** can FuzzTest be built on its own, on top of isolated copies of
Abseil, RE2 and GoogleTest, and without ANTLR? **Answer:** yes, in unit-test mode,
with CMake 3.25.0 and 4.2.3.

Run it inside the devcontainer. It takes about half a minute and writes only to
`build/`:

```sh
./run.sh
CMAKE="uvx cmake@3.25" WORK=work-3.25 ./run.sh
```

- `cmake/re2.cmake` and `cmake/fuzztest.cmake`: the recipes.
- `recipe-project/`: the project that sacrist would generate around a recipe. It
  exports the recipe's targets from the build tree.
- `target/`: a program with two fuzz targets and an ordinary test.
- `run.sh`: builds everything and checks the acceptance criteria.

## Findings

- **ANTLR is not needed by the library.** Only `grammar_codegen/` uses it, a tool
  that turns `.g4` files into headers for the `InGrammar` domains. FuzzTest's root
  `CMakeLists.txt` fetches it always, with no option to turn it off, so the recipe
  skips that file and adds the library directories itself. What is lost is
  generating headers from grammars, including the JSON one that ships with
  FuzzTest. `InGrammar` still works with a header that is already generated.
- **The recipe depends on FuzzTest's internal layout:** four directories and two
  helper files. The layout does change: after the 2026-06-29 release, `main` added
  `framework_shared/`, so the recipe has to be revised when FuzzTest is updated.
- **RE2's recipe is two lines.** RE2's target already has its source directory as an
  include path in the build tree, which exposes the headers it does not install.
- **Exported names need help from the recipe.** FuzzTest calls its targets
  `fuzztest_<x>` and only the aliases are `fuzztest::<x>`. Aliases are not exported,
  so the recipe sets `EXPORT_NAME`. Otherwise the rule in the design would give
  `fuzztest::fuzztest_<x>`. To do so it calls `proto_library_targets`, a function of
  the generated project: sacrist has to offer something like it to recipes, or
  handle such prefixes itself.
- **The generated project cannot have the package's name.** `project(<name>)` sets
  `<name>_SOURCE_DIR`, the variable that recipes use, to its own directory. The
  first configure works and the second one breaks.
- **A recipe's dependencies have to reach its config file.** The generated
  `<name>-config.cmake` calls `find_dependency` for each one, or the exported
  targets refer to targets that do not exist.
- **One revision for everyone works here.** FuzzTest asks for older versions of the
  three libraries, and builds with those used for issue #1. It would also build
  GoogleTest with `GTEST_HAS_ABSL`, and works without it.

## Not covered

- Fuzzing mode, which is issue #3.
- `InGrammar`, FlatBuffers and Protocol Buffers domains.
- arm64.
