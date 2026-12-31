#!/usr/bin/env bash
# PROTOTYPE: throwaway code, see README.md.
# Builds everything in build/ and checks each acceptance criterion of issue #3.
# CMAKE=<command> selects another CMake, and WORK=<name> another directory in
# build/, so that two runs can go side by side.
set -euo pipefail
cd "$(dirname "$0")"
root=$PWD
out=$root/build
work=$out/${WORK:-work}
read -ra cmake <<< "${CMAKE:-cmake}"
failures=0

mkdir -p "$out/src"
rm -rf "$work"
mkdir -p "$work"
"${cmake[@]}" --version | head -1

# Based on fuzztest_setup_fuzzing_flags in FuzzTest's own CMake, but here the flags
# come from the profile and reach every library. -O2 and the smaller debug
# information are choices of this prototype.
fuzz_flags="-O2 -gline-tables-only -fno-omit-frame-pointer -UNDEBUG"
fuzz_flags+=" -DFUZZING_BUILD_MODE_UNSAFE_FOR_PRODUCTION -DADDRESS_SANITIZER"
fuzz_flags+=" -fsanitize=address -fsanitize-coverage=inline-8bit-counters"
fuzz_flags+=" -fsanitize-coverage=trace-cmp"

fetch() { # name repository commit
  local dir=$out/src/$1
  [[ -d $dir/.git ]] || git init -q "$dir"
  if [[ $(git -C "$dir" rev-parse -q --verify HEAD || true) != "$3" ]]; then
    git -C "$dir" fetch -q --depth 1 "https://github.com/$2" "$3"
    git -C "$dir" checkout -q "$3"
  fi
}

build() { # profile source-directory name deps build-target [cmake-argument...]
  local profile=$1 source=$2 name=$3 deps=$4 target=$5
  shift 5
  local dir=$work/$profile/$name
  local flags=(-DCMAKE_BUILD_TYPE=Release)
  # With no build type, because Release would put -DNDEBUG after -UNDEBUG.
  [[ $profile != fuzz ]] || flags=(-DCMAKE_BUILD_TYPE=
    "-DCMAKE_C_FLAGS=$fuzz_flags" "-DCMAKE_CXX_FLAGS=$fuzz_flags")
  mkdir -p "$dir"
  { "${cmake[@]}" -S "$source" -B "$dir" -G Ninja "${flags[@]}" \
    -DCMAKE_C_COMPILER=clang -DCMAKE_CXX_COMPILER=clang++ \
    -DCMAKE_EXE_LINKER_FLAGS=-fuse-ld=lld -DCMAKE_EXPORT_COMPILE_COMMANDS=ON \
    -DCMAKE_CXX_STANDARD=20 -DCMAKE_CXX_STANDARD_REQUIRED=ON \
    -DCMAKE_CXX_EXTENSIONS=OFF -DCMAKE_POSITION_INDEPENDENT_CODE=ON \
    "-DCMAKE_PROJECT_TOP_LEVEL_INCLUDES=$root/../dependency-provider/provider.cmake" \
    "-DPROTO_DEPS=$deps" -DPROTO_SYSTEM=Threads "$@" \
    && "${cmake[@]}" --build "$dir" --target "$target"
  } > "$dir.log" 2>&1 || { tail -40 "$dir.log"; exit 1; }
}

graph() { # profile
  local profile=$1 dir=$work/$1
  local prefix=$dir/prefix recipes=$root/../fuzztest
  local absl="absl=absl@$prefix/abseil" gtest="GTest=GTest@$prefix/googletest"
  local re2="re2=re2@$dir/re2" fuzztest="fuzztest=fuzztest@$dir/fuzztest"
  build "$profile" "$out/src/googletest" googletest "" install \
    "-DCMAKE_INSTALL_PREFIX=$prefix/googletest" & local googletest_pid=$!
  build "$profile" "$out/src/abseil" abseil "" install \
    "-DCMAKE_INSTALL_PREFIX=$prefix/abseil" \
    -DABSL_ENABLE_INSTALL=ON -DABSL_PROPAGATE_CXX_STD=ON
  build "$profile" "$recipes/recipe-project" re2 "$absl" all \
    -DPROTO_NAME=re2 -DPROTO_USES=absl "-DPROTO_RECIPE=$recipes/cmake/re2.cmake" \
    "-Dre2_SOURCE_DIR=$out/src/re2"
  wait "$googletest_pid"
  build "$profile" "$recipes/recipe-project" fuzztest "$absl;$re2;$gtest" all \
    -DPROTO_NAME=fuzztest "-DPROTO_USES=absl;re2;GTest" \
    "-DPROTO_RECIPE=$recipes/cmake/fuzztest.cmake" \
    "-Dfuzztest_SOURCE_DIR=$out/src/fuzztest"
  build "$profile" target target "$absl;$re2;$gtest;$fuzztest" all
}

check() { # description command...
  local description=$1
  shift
  if "$@"; then
    echo "ok    $description"
  else
    echo "FAIL  $description"
    failures=$((failures + 1))
  fi
}

fetch abseil abseil/abseil-cpp 2065f4ded0558c6f89fee67c8e5228feb4eb960e       # 20260817.0
fetch re2 google/re2 bacc11854a14cb9dc628f95a489c611a15268431                 # 2026-12-08
fetch googletest google/googletest 063de7e9578f82b369302001269680b4b1553359   # v1.18.0
fetch fuzztest google/fuzztest 704efb341c23011cab2a750efcdd16ad04882c80       # 2026-06-29

echo; echo "== The same graph in two profiles"
graph plain & plain_pid=$!
graph fuzz
wait "$plain_pid"
echo "ok    both graphs built, side by side"

# An object with AddressSanitizer calls __asan_init. One with coverage has a
# section for its counters.
count_objects() { # profile name
  local objects asan coverage
  mapfile -t objects < <(find "$work/$1/$2" -name '*.o')
  asan=$(nm -A -u "${objects[@]}" 2>/dev/null | grep -c ' __asan_init$' || true)
  coverage=$(llvm-readelf -S "${objects[@]}" \
    | awk '/^File: /{ file = $2 } /__sancov_cntrs/{ seen[file] } END { print length(seen) }')
  echo "${#objects[@]} $asan $coverage"
}
names=(abseil re2 googletest fuzztest target)
for profile in plain fuzz; do
  for name in "${names[@]}"; do
    count_objects "$profile" "$name" > "$work/$profile/$name.count" &
  done
done
wait
instrumented() { # name
  local total asan coverage
  read -r total asan coverage < "$work/fuzz/$1.count"
  # Every source is compiled with assertions and all the flags.
  local flag commands=$work/fuzz/$1/compile_commands.json sources
  sources=$(grep -c '"command":' "$commands")
  ! grep -q -- '-DNDEBUG' "$commands" || return
  for flag in $fuzz_flags; do
    (($(grep '"command":' "$commands" | grep -c -- " $flag ") == sources)) || return
  done
  # FuzzTest turns coverage off for its own code.
  ((total > 0 && asan == total && coverage > 0)) || [[ $1 == fuzztest && $asan == "$total" ]]
}
uninstrumented() { # name
  local total asan coverage
  read -r total asan coverage < "$work/plain/$1.count"
  ((total > 0 && asan == 0 && coverage == 0))
}
echo; echo "== Instrumentation (objects, with ASan, with coverage)"
for name in "${names[@]}"; do
  echo "        $name: plain $(< "$work/plain/$name.count"), fuzz $(< "$work/fuzz/$name.count")"
  check "$name: every fuzz object has ASan and all the flags" instrumented "$name"
  check "$name: no plain object is instrumented" uninstrumented "$name"
done
own_archives() { # profile
  # The target's own archive has a path relative to its build directory.
  (cd "$work/$1/target" \
    && grep -oE '[^ ():]+\.a' fuzz_target.map | sort -u | xargs realpath | sort -u) \
    > "$work/$1/archives.txt"
  local library
  # Not RE2: the linker takes nothing from it, because the target has no InRegexp.
  for library in absl gtest fuzztest message; do
    grep -q "^$work/$1/.*/lib$library" "$work/$1/archives.txt" || return
  done
  # What is left are the toolchain's own archives.
  ! grep -v "^$work/$1/" "$work/$1/archives.txt" | grep -vE '/(libclang_rt\.[^/]*|libc_nonshared|libgcc[^/]*)\.a$'
}
check "the plain target only links plain archives" own_archives plain
check "the fuzz target only links instrumented archives" own_archives fuzz

echo; echo "== Fuzzing"
run() { # output profile argument...
  local output=$1 profile=$2 status=0
  shift 2
  (cd "$work" && timeout 90 "$profile/target/fuzz_target" "$@") > "$work/$output.txt" 2>&1 || status=$?
  echo "$status" > "$work/$output.status"
}
run plain-unit plain & run fuzz-unit fuzz &
run plain-fuzzing plain --fuzz=Message.ReadsAnyMessage --fuzz_for=5s &
wait
status() { cat "$work/$1.status"; }
check "control: the plain target passes in unit-test mode" test "$(status plain-unit)" == 0
echo "        instrumented target in unit-test mode exits with $(status fuzz-unit)"
echo "        plain target with --fuzz exits with $(status plain-fuzzing)"

# How long it takes depends on the random seed: one attempt in five found nothing
# in 55 seconds. Eight run at the same time, and the first to find the bug ends it.
attempts=()
for n in {1..8}; do
  timeout 60 "$work/fuzz/target/fuzz_target" --fuzz=Message.ReadsAnyMessage \
    --fuzz_for=50s > "$work/attempt-$n.txt" 2>&1 & attempts+=($!)
done
winner=
for _ in {1..8}; do
  # A process that ends with an error is one that found something.
  if ! wait -n -p ended "${attempts[@]}"; then
    for n in {1..8}; do [[ ${attempts[n - 1]} != "$ended" ]] || winner=$n; done
    break
  fi
done
kill "${attempts[@]}" 2>/dev/null || true
wait
cp "$work/attempt-${winner:-1}.txt" "$work/fuzzing.txt"
finds_bug() {
  grep -A1 '^argument 0' "$work/fuzzing.txt" | grep -q '"FUZZ"' \
    && grep -q 'heap-buffer-overflow' "$work/fuzzing.txt" \
    && grep -q 'FirstPayloadByte.*message.cpp:14' "$work/fuzzing.txt"
}
check "with --fuzz it finds the planted bug and reports input and line" finds_bug
grep -E "^(Elapsed time|Total runs|argument 0)" "$work/fuzzing.txt" | sed "s/^/        /" || true

echo
((failures == 0)) && echo "All checks passed" || { echo "$failures checks failed"; exit 1; }
