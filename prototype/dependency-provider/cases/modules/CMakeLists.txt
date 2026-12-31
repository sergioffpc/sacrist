cmake_minimum_required(VERSION 3.25)
project(modules C CXX)
# Modules that ship with CMake: does each one find something on this machine?
foreach(name Threads OpenMP Git Python3 ZLIB OpenSSL GTest)
  find_package(${name} QUIET)
  message(STATUS "RESULT ${name}_FOUND=${${name}_FOUND}")
endforeach()
