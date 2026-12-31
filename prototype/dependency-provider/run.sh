#!/usr/bin/env bash
# PROTOTYPE: throwaway code, see README.md.
# Builds everything in build/ and checks each acceptance criterion of issue #1.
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

configure() { # source-directory build-name [cmake-argument...]
  local source=$1 name=$2
  shift 2
  "${cmake[@]}" -S "$source" -B "$work/$name" -G Ninja \
    -DCMAKE_C_COMPILER=clang -DCMAKE_CXX_COMPILER=clang++ \
    -DCMAKE_EXE_LINKER_FLAGS=-fuse-ld=lld -DCMAKE_BUILD_TYPE=Release \
    -DCMAKE_CXX_STANDARD=20 -DCMAKE_CXX_STANDARD_REQUIRED=ON \
    -DCMAKE_CXX_EXTENSIONS=OFF -DCMAKE_POSITION_INDEPENDENT_CODE=ON \
    "$@" > "$work/$name.log" 2>&1
}

provided() { # source-directory build-name deps system [cmake-argument...]
  local source=$1 name=$2 deps=$3 system=$4
  shift 4
  configure "$source" "$name" \
    "-DCMAKE_PROJECT_TOP_LEVEL_INCLUDES=$root/provider.cmake" \
    "-DPROTO_DEPS=$deps" "-DPROTO_SYSTEM=$system" \
    "-DPROTO_LOG=$work/requests.txt" "$@"
}

install() { # name deps [cmake-argument...]
  local name=$1 deps=$2
  shift 2
  provided "$out/src/$name" "$name" "$deps" Threads \
    "-DCMAKE_INSTALL_PREFIX=$prefix/$name" "$@" \
    || { cat "$work/$name.log"; exit 1; }
  "${cmake[@]}" --build "$work/$name" --target install >> "$work/$name.log" 2>&1 \
    || { tail -40 "$work/$name.log"; exit 1; }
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

results() { grep -h 'RESULT' "$work/$1.log" | sed 's/^-- RESULT /        /'; }
# CMake wraps long messages, so the error is compared without line breaks.
stops_naming() { # build-name package
  local log
  log=$(tr -s ' \n' ' ' < "$work/$1.log")
  [[ ! -f $work/$1/build.ninja && $log == *"CMake Error"*"'$2'"*"which is not declared"* ]]
}

fetch abseil abseil/abseil-cpp 2065f4ded0558c6f89fee67c8e5228feb4eb960e       # 20260817.0
fetch re2 google/re2 bacc11854a14cb9dc628f95a489c611a15268431                 # 2026-12-08
fetch googletest google/googletest 063de7e9578f82b369302001269680b4b1553359   # v1.18.0

absl=absl=absl@$prefix/abseil
re2=re2=re2@$prefix/re2

# Independent steps run at the same time. The checks read their logs afterwards.
echo; echo "== Isolated builds"
install googletest "" & googletest_pid=$!
install abseil "" -DABSL_ENABLE_INSTALL=ON -DABSL_PROPAGATE_CXX_STD=ON
install re2 "$absl"
wait "$googletest_pid"
echo "ok    three separate builds installed"

# Weak symbols do not count: they are inline functions from Abseil's headers.
archive=$(find "$prefix/re2" -name libre2.a)
nm -C "$archive" > "$work/re2-symbols.txt" 2>/dev/null
no_absl_copy() {
  ! grep -qE ' [TDBR] absl::' "$work/re2-symbols.txt" \
    && grep -qE ' U absl::' "$work/re2-symbols.txt"
}
check "RE2 was configured with the built Abseil" \
  grep -q "^absl_DIR:PATH=$prefix/abseil/" "$work/re2/CMakeCache.txt"
check "libre2.a contains no Abseil of its own" no_absl_copy

consumer() { # build-name googletest-prefix
  provided consumer "$1" "$absl;$re2;GTest=GTest@$2" Threads \
    && "${cmake[@]}" --build "$work/$1" >> "$work/$1.log" 2>&1 \
    && "$work/$1/consumer_test" >> "$work/$1.log" 2>&1
}
# GoogleTest built with Threads undeclared, and the consumer on top of it.
strict_googletest() {
  provided "$out/src/googletest" strict-googletest "" "" \
    "-DCMAKE_INSTALL_PREFIX=$prefix/strict-googletest" \
    && "${cmake[@]}" --build "$work/strict-googletest" --target install \
      >> "$work/strict-googletest.log" 2>&1 \
    && consumer strict-consumer "$prefix/strict-googletest"
}

# Runs a step in the background and records whether it succeeded.
start() { # step command...
  local step=$1
  shift
  { if "$@"; then echo yes; else echo no; fi > "$work/$step.status"; } &
}
succeeded() { [[ $(< "$work/$1.status") == yes ]]; }

start consumer consumer consumer "$prefix/googletest"
start strict-consumer strict_googletest
start required provided cases/required required "" ""
start fetchcontent provided cases/fetchcontent fetchcontent "" ""
start fetchcontent-find-args \
  provided cases/fetchcontent-find-args fetchcontent-find-args "" ""
start optional-control \
  configure cases/optional optional-control "-DCMAKE_PREFIX_PATH=$prefix/abseil"
optional_twice() {
  provided cases/optional optional "" "" "-DCMAKE_PREFIX_PATH=$prefix/abseil" || return
  echo yes > "$work/optional.status"
  "${cmake[@]}" "$work/optional" > "$work/optional-again.log" 2>&1
}
start optional-again optional_twice
start fetchcontent-declared provided cases/fetchcontent-declared \
  fetchcontent-declared "googletest=GTest@$prefix/googletest" Threads
start declared provided cases/declared declared \
  "$absl;Abseil=absl@$prefix/abseil;GTest=GTest@$prefix/googletest" Threads \
  "-DEXPECTED_PREFIX=$prefix"
start modules-control configure cases/modules modules-control
start modules provided cases/modules modules "" ""
start strict-abseil provided "$out/src/abseil" strict-abseil "" "" \
  -DABSL_PROPAGATE_CXX_STD=ON
start strict-re2 provided "$out/src/re2" strict-re2 "$absl" ""
wait

echo; echo "== Consumer"
check "the test program builds and passes" succeeded consumer
grep -E '^\[  (PASSED|FAILED)' "$work/consumer.log" || true

echo; echo "== Undeclared requests"
check "find_package(REQUIRED) stops and names the package" stops_naming required ZLIB
check "FetchContent stops and names the package" stops_naming fetchcontent fmt
check "FetchContent with FIND_PACKAGE_ARGS stops too" stops_naming fetchcontent-find-args fmt
all_requests() { # build-name result
  succeeded "$1" && [[ $(grep -c "RESULT .*: $2\$" "$work/$1.log") == 11 ]]
}
check "control: without the provider, the machine has both" \
  all_requests optional-control found
check "optional find_package counts as not found" all_requests optional "not found"
results optional
check "and again when configured a second time" all_requests optional-again "not found"

echo; echo "== Declared find_package"
always_built_copy() {
  succeeded declared && [[ $(grep -c 'RESULT .*: built copy$' "$work/declared.log") == 7 ]]
}
check "it always uses the built copy" always_built_copy
results declared

echo; echo "== Declared FetchContent"
uses_built_copy() {
  succeeded fetchcontent-declared \
    && grep -q 'RESULT GTest::gtest_main: exists' "$work/fetchcontent-declared.log"
}
check "it uses the built copy, without downloading" uses_built_copy
results fetchcontent-declared

echo; echo "== CMake's own modules"
echo "      Without the provider:"
results modules-control
echo "      With the provider, nothing declared:"
results modules
echo "      With Threads undeclared:"
check "Abseil stops and names Threads" stops_naming strict-abseil Threads
check "RE2 stops and names Threads" stops_naming strict-re2 Threads
for name in googletest strict-googletest; do
  echo "        $name is built with $(grep -oh 'GTEST_HAS_PTHREAD=[01]' "$work/$name/build.ninja" | sort -u)"
done
if succeeded strict-consumer; then
  echo "        the consumer of strict-googletest passes"
else
  echo "        the consumer of strict-googletest fails:"
  grep -E 'error:|FAILED' "$work/strict-consumer.log" | head -8 | cut -c1-200 || true
fi

echo; echo "== Requests the provider received"
sort "$work/requests.txt" | uniq -c

echo
((failures == 0)) && echo "All checks passed" || { echo "$failures checks failed"; exit 1; }
