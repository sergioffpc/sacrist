# PROTOTYPE: the project that sacrist would generate to build a library that has
# a recipe. Input variables:
#   PROTO_NAME    name of the package
#   PROTO_RECIPE  the recipe
#   PROTO_USES    packages that the library links against
#   <name>_SOURCE_DIR
cmake_minimum_required(VERSION 3.25)
# Not project(${PROTO_NAME}): that would set <name>_SOURCE_DIR to this directory,
# and the recipe would get it from the second configure on.
project(${PROTO_NAME}_recipe C CXX)

# Sets <out> to every library target in this project.
function(proto_library_targets out)
  set(directories "${CMAKE_SOURCE_DIR}")
  set(result "")
  while(directories)
    list(POP_FRONT directories directory)
    get_property(children DIRECTORY "${directory}" PROPERTY SUBDIRECTORIES)
    list(APPEND directories ${children})
    get_property(targets DIRECTORY "${directory}" PROPERTY BUILDSYSTEM_TARGETS)
    foreach(target IN LISTS targets)
      get_target_property(type ${target} TYPE)
      if(type MATCHES "_LIBRARY$")
        list(APPEND result ${target})
      endif()
    endforeach()
  endwhile()
  set(${out} "${result}" PARENT_SCOPE)
endfunction()

foreach(package IN LISTS PROTO_USES)
  find_package(${package} REQUIRED)
endforeach()
include("${PROTO_RECIPE}")

# Exported from the build tree: no install() needed.
proto_library_targets(targets)
export(TARGETS ${targets} NAMESPACE ${PROTO_NAME}::
  FILE "${CMAKE_BINARY_DIR}/${PROTO_NAME}-targets.cmake")
set(config "include(CMakeFindDependencyMacro)\n")
foreach(package IN LISTS PROTO_USES)
  string(APPEND config "find_dependency(${package})\n")
endforeach()
string(APPEND config
  "include(\"\${CMAKE_CURRENT_LIST_DIR}/${PROTO_NAME}-targets.cmake\")\n")
file(WRITE "${CMAKE_BINARY_DIR}/${PROTO_NAME}-config.cmake" "${config}")
