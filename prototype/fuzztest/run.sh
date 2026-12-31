#!/usr/bin/env bash
# PROTOTYPE: throwaway code, see README.md.
# Builds everything in build/ and checks each acceptance criterion of issue #2.
# CMAKE=<command> selects another CMake, and WORK=<name> another directory in
# build/, so that two runs can go side by side.
set -euo pipefail
cd "$(dirname "$0")"
root=$PWD
out=$root/build
work=$out/${WORK:-work}
prefix=$work/prefix
read -ra cmake <<< "${CMAKE:-cmake}"
failures=0

mkdir -p "$out/src"
rm -rf "$work"
mkdir -p "$work"
"${cmake[@]}" --version | head -1

fetch() { # name repository commit
  local dir=$out/src/$1
  [[ -d $dir/.git ]] || git init -q "$dir"
  if [[ $(git -C "$dir" rev-parse -q --verify HEAD || true) != "$3" ]]; then
    git -C "$dir" fetch -q --depth 1 "https://github.com/$2" "$3"
    git -C "$dir" checkout -q "$3"
  fi
}

# Every configure step runs in a network namespace with no interfaces, so a
# download would fail.
build() { # source-directory name deps build-target [cmake-argument...]
  local source=$1 name=$2 deps=$3 target=$4
  shift 4
  { unshare --map-root-user --net "${cmake[@]}" -S "$source" -B "$work/$name" -G Ninja \
    -DCMAKE_C_COMPILER=clang -DCMAKE_CXX_COMPILER=clang++ \
    -DCMAKE_EXE_LINKER_FLAGS=-fuse-ld=lld -DCMAKE_BUILD_TYPE=Release \
    -DCMAKE_CXX_STANDARD=20 -DCMAKE_CXX_STANDARD_REQUIRED=ON \
    -DCMAKE_CXX_EXTENSIONS=OFF -DCMAKE_POSITION_INDEPENDENT_CODE=ON \
    "-DCMAKE_PROJECT_TOP_LEVEL_INCLUDES=$root/../dependency-provider/provider.cmake" \
    "-DPROTO_DEPS=$deps" -DPROTO_SYSTEM=Threads "-DPROTO_LOG=$work/requests.txt" "$@" \
    && "${cmake[@]}" --build "$work/$name" --target "$target"
  } > "$work/$name.log" 2>&1 || { tail -40 "$work/$name.log"; exit 1; }
}

with_recipe() { # name deps uses
  build recipe-project "$1" "$2" all "-DPROTO_NAME=$1" "-DPROTO_USES=$3" \
    "-DPROTO_RECIPE=$root/cmake/$1.cmake" "-D$1_SOURCE_DIR=$out/src/$1"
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

absl="absl=absl@$prefix/abseil"
gtest="GTest=GTest@$prefix/googletest"
re2="re2=re2@$work/re2"
fuzztest="fuzztest=fuzztest@$work/fuzztest"

echo; echo "== Isolated builds, configured without a network"
build "$out/src/googletest" googletest "" install \
  "-DCMAKE_INSTALL_PREFIX=$prefix/googletest" & googletest_pid=$!
build "$out/src/abseil" abseil "" install "-DCMAKE_INSTALL_PREFIX=$prefix/abseil" \
  -DABSL_ENABLE_INSTALL=ON -DABSL_PROPAGATE_CXX_STD=ON
with_recipe re2 "$absl" absl
wait "$googletest_pid"
with_recipe fuzztest "$absl;$re2;$gtest" "absl;re2;GTest"
echo "ok    Abseil and GoogleTest installed, RE2 and FuzzTest built by their recipes"

no_network() {
  [[ $(unshare --map-root-user --net cat /proc/net/dev | grep -oE '^ *[^ |]+:' | tr -d ' ') == lo: ]]
}
check "control: the configure steps only had a loopback interface" no_network
nothing_fetched() {
  [[ ! -e $work/fuzztest/_deps ]] && ! grep -q '^fuzztest_recipe: .*FetchContent' "$work/requests.txt"
}
check "FuzzTest did not use FetchContent" nothing_fetched
# FuzzTest's own CMakeLists.txt, with its other three dependencies declared.
without_recipe_stops() {
  ! (build "$out/src/fuzztest" fuzztest-upstream \
      "abseil-cpp=${absl#*=};re2=${re2#*=};googletest=${gtest#*=};$absl" all) > /dev/null \
    && grep -q "'antlr_cpp'" "$work/fuzztest-upstream.log"
}
check "control: without the recipe, FuzzTest stops at ANTLR" without_recipe_stops
check "RE2 and FuzzTest were not installed" test ! -e "$prefix/re2" -a ! -e "$prefix/fuzztest"

configures_again() { # name
  "${cmake[@]}" "$work/$1" > "$work/$1-again.log" 2>&1 \
    && ninja -C "$work/$1" -n | grep -q 'no work to do'
}
check "RE2 configures a second time with nothing to rebuild" configures_again re2
check "FuzzTest configures a second time with nothing to rebuild" configures_again fuzztest

echo; echo "== Fuzz target in unit-test mode"
build target target "$absl;$re2;$gtest;$fuzztest" all
run_target() { "$work/target/fuzz_target" > "$work/fuzz_target.txt" 2>&1; }
check "the target passes" run_target
grep -E '^\[ +(OK|PASSED|FAILED) ' "$work/fuzz_target.txt" || true
check "all three tests ran" grep -q 'PASSED  \] 3 tests' "$work/fuzz_target.txt"

echo; echo "== One GoogleTest and one Abseil"
# Archives in the link map, one line each.
grep -oE '/[^ ():]+\.a' "$work/target/fuzz_target.map" | xargs -n1 realpath | sort -u \
  > "$work/archives.txt"
only_from() { # archive-pattern directory
  grep -E "/$1" "$work/archives.txt" > "$work/matches.txt" \
    && ! grep -vq "^$2/" "$work/matches.txt"
}
check "every Abseil archive is the isolated one" only_from 'libabsl_' "$prefix/abseil"
check "every GoogleTest archive is the isolated one" only_from 'libg(test|mock)' "$prefix/googletest"
# A copy could also be compiled into another library. Weak symbols are inline
# functions from the headers, so they do not count.
own_copy() { # archive...
  nm -C --defined-only "$@" 2>/dev/null > "$work/symbols.txt" || true
  [[ -s $work/symbols.txt ]] && grep -E ' [TDBR] (absl|testing)::' "$work/symbols.txt" > "$work/copies.txt"
}
mapfile -t recipe_archives < <(find "$work/re2" "$work/fuzztest" -name '*.a')
no_own_copy() {
  ((${#recipe_archives[@]} > 1)) && ! own_copy "${recipe_archives[@]}" && [[ -s $work/symbols.txt ]]
}
check "RE2 and FuzzTest contain no copy of their own" no_own_copy
check "control: the same search finds Abseil in its own archive" \
  own_copy "$(find "$prefix/abseil" -name libabsl_strings.a)"
nothing_shared() { ! ldd "$work/target/fuzz_target" | grep -E 'absl|gtest|gmock|re2|fuzztest'; }
check "none of the libraries is linked as a shared one" nothing_shared
one_header() { # header prefix
  ninja -C "$work/target" -t deps | grep -oE "/.*/$1\$" | xargs realpath | sort -u > "$work/headers.txt"
  [[ $(wc -l < "$work/headers.txt") == 1 ]] && grep -q "^$2/" "$work/headers.txt"
}
check "the target includes Abseil's headers from one place" one_header absl/base/config.h "$prefix/abseil"
check "the target includes GoogleTest's headers from one place" one_header gtest/gtest.h "$prefix/googletest"
awk -F/ '{ sub(/_.*|\.a$/, "", $NF); n[$NF]++ } END { for (k in n) print "        " k ": " n[k] " archives" }' \
  "$work/archives.txt" | sort

echo; echo "== Requests the provider received"
sort "$work/requests.txt" | uniq -c

echo
((failures == 0)) && echo "All checks passed" || { echo "$failures checks failed"; exit 1; }
