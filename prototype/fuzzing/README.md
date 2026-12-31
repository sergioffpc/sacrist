# PROTOTYPE: a planted bug found in fuzzing mode

Throwaway code for [issue #3](https://github.com/sergioffpc/sacrist/issues/3). It
stays on its branch and is not merged into `develop`. It uses the provider of
[issue #1](../dependency-provider/README.md) and the recipes of
[issue #2](../fuzztest/README.md), unchanged.

**Question:** do isolated builds, the provider and the recipes hold when the whole
graph is built with the flags of FuzzTest's fuzzing mode? **Answer:** yes, with
CMake 3.25.0 and 4.2.3. The fuzzer finds the planted bug and reports it.

Run it inside the devcontainer. It takes about a minute and writes only to
`build/`:

```sh
./run.sh
CMAKE="uvx cmake@3.25" WORK=work-3.25 ./run.sh
```

- `target/message.cpp`: the code under test, with the planted bug.
- `target/fuzz_target.cpp`: the fuzz target.
- `run.sh`: builds the graph in two profiles and checks the acceptance criteria.

## Findings

- **The flags can come from the profile.** `run.sh` passes them to every configure
  step through `CMAKE_C_FLAGS` and `CMAKE_CXX_FLAGS`. FuzzTest's own CMake function
  that sets them is not used, and the recipes do not know about fuzzing.
- **Assertions need care.** FuzzTest's flags include `-UNDEBUG`, but CMake puts the
  `-DNDEBUG` of its `Release` build type after them and wins. The fuzz profile here
  uses no build type and gives `-O2` itself. `RelWithDebInfo` and `MinSizeRel` add
  `-DNDEBUG` too. The optimization level of the build type also wins over one in
  `CMAKE_CXX_FLAGS`. Setting `CMAKE_CXX_FLAGS_<TYPE>` avoids both.
- **Every object is built with AddressSanitizer.** FuzzTest turns coverage off for
  its own code, so its objects have none.
- **A binary built without the flags cannot fuzz.** With `--fuzz`, it fails and asks
  to be built with `--config=fuzztest`, which is a Bazel option.
- **How long it takes to find the bug varies.** With 24 random seeds, 19 found it
  within 55 seconds, and 11 of those in less than one. `run.sh` therefore makes
  eight attempts at the same time and stops at the first that finds it.

## Not covered

- Compatibility mode with libFuzzer, and keeping a corpus between runs.
- arm64.
