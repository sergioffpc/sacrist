cmake_minimum_required(VERSION 3.25)
project(consumer CXX)
find_package(absl REQUIRED)
find_package(re2 REQUIRED)
find_package(GTest REQUIRED)
add_executable(consumer_test consumer_test.cpp)
target_link_libraries(consumer_test PRIVATE
  absl::flat_hash_map absl::strings re2::re2 GTest::gtest_main)
