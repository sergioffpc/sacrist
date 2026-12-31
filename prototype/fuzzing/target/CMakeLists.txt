cmake_minimum_required(VERSION 3.25)
project(target CXX)
find_package(fuzztest REQUIRED)
add_library(message message.cpp)
add_executable(fuzz_target fuzz_target.cpp)
target_link_libraries(fuzz_target PRIVATE
  message fuzztest::fuzztest fuzztest::fuzztest_gtest_main)
target_link_options(fuzz_target PRIVATE
  "-Wl,-Map=${CMAKE_BINARY_DIR}/fuzz_target.map")
