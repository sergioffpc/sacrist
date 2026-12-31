# PROTOTYPE: throwaway code, see README.md.
#
# Loaded through CMAKE_PROJECT_TOP_LEVEL_INCLUDES. Input variables:
#   PROTO_DEPS    list of <requested name>=<package name>@<install prefix>
#   PROTO_SYSTEM  names answered by CMake's own find_package
#   PROTO_LOG     file that receives one line per request

function(proto_log outcome)
  list(JOIN ARGN " " request)
  message(STATUS "[provider] ${outcome}: ${request}")
  if(PROTO_LOG)
    file(APPEND "${PROTO_LOG}" "${PROJECT_NAME}: ${outcome}: ${request}\n")
  endif()
endfunction()

# Sets proto_package and proto_prefix, both empty if the name is not declared.
function(proto_lookup name ignore_case)
  set(package "")
  set(prefix "")
  foreach(dep IN LISTS PROTO_DEPS)
    string(REGEX MATCH "^([^=]+)=([^@]+)@(.+)$" _ "${dep}")
    set(key "${CMAKE_MATCH_1}")
    set(found_package "${CMAKE_MATCH_2}")
    set(found_prefix "${CMAKE_MATCH_3}")
    if(ignore_case)
      string(TOLOWER "${key}" key)
      string(TOLOWER "${name}" name)
    endif()
    if(key STREQUAL name)
      set(package "${found_package}")
      set(prefix "${found_prefix}")
    endif()
  endforeach()
  set(proto_package "${package}" PARENT_SCOPE)
  set(proto_prefix "${prefix}" PARENT_SCOPE)
endfunction()

# Makes CMake's own search report "not found". A false <name>_FOUND is not an
# answer from the provider: CMake then searches the machine, and it reads
# CMAKE_DISABLE_FIND_PACKAGE_<name> before it calls the provider. But that search
# looks first in the redirects directory, which CMake empties on every configure.
function(proto_hide name)
  proto_unhide()
  cmake_parse_arguments(PARSE_ARGV 1 arg "" "" "NAMES;CONFIGS")
  set(files "")
  foreach(file_name IN LISTS name arg_NAMES)
    string(TOLOWER "${file_name}" file_name)
    list(APPEND files "${file_name}-config")
  endforeach()
  list(TRANSFORM arg_CONFIGS REPLACE "\\.cmake$" "")
  list(APPEND files ${arg_CONFIGS})
  foreach(file IN LISTS files)
    set(file "${CMAKE_FIND_PACKAGE_REDIRECTS_DIR}/${file}")
    file(WRITE "${file}.cmake" "set(\${CMAKE_FIND_PACKAGE_NAME}_FOUND FALSE)\n")
    file(WRITE "${file}-version.cmake"
      "set(PACKAGE_VERSION_COMPATIBLE TRUE)\nset(PACKAGE_VERSION_EXACT TRUE)\n")
    set_property(GLOBAL APPEND PROPERTY proto_hidden
      "${file}.cmake" "${file}-version.cmake")
  endforeach()
endfunction()

# The files only serve the request that wrote them: left behind, they would also
# hide a declared package whose file name is the same.
function(proto_unhide)
  get_property(files GLOBAL PROPERTY proto_hidden)
  if(files)
    file(REMOVE ${files})
  endif()
  set_property(GLOBAL PROPERTY proto_hidden "")
endfunction()

# Sets proto_args to the arguments that find the built copy, whatever the caller
# said about where to search.
function(proto_built_copy_args package prefix)
  cmake_parse_arguments(PARSE_ARGV 2 arg
    "EXACT;QUIET;REQUIRED;GLOBAL;NO_POLICY_SCOPE;OPTIONAL;MODULE;CONFIG;NO_MODULE;NO_DEFAULT_PATH"
    "" "COMPONENTS;OPTIONAL_COMPONENTS;NAMES;CONFIGS;HINTS;PATHS;PATH_SUFFIXES")
  set(args "")
  # What is left is the version, and the components that follow REQUIRED.
  foreach(value IN LISTS arg_UNPARSED_ARGUMENTS)
    if(value MATCHES "^[0-9]" AND NOT args)
      set(args "${value}")
    elseif(NOT value MATCHES "^(NO_|CMAKE_FIND_ROOT_PATH_BOTH|ONLY_CMAKE)")
      list(APPEND arg_COMPONENTS "${value}")
    endif()
  endforeach()
  foreach(option EXACT QUIET REQUIRED GLOBAL NO_POLICY_SCOPE)
    if(arg_${option})
      list(APPEND args ${option})
    endif()
  endforeach()
  foreach(option COMPONENTS OPTIONAL_COMPONENTS)
    if(arg_${option})
      list(APPEND args ${option} ${arg_${option}})
    endif()
  endforeach()
  list(APPEND args CONFIG NAMES ${package} PATHS "${prefix}" NO_DEFAULT_PATH)
  set(proto_args "${args}" PARENT_SCOPE)
endfunction()

# These are macros because find_package sets variables in the caller's scope.
# A package's config file calls find_package again, which overwrites the proto_*
# variables: they must not be read after a find_package.
macro(proto_find_built_copy name)
  proto_unhide()
  proto_built_copy_args("${proto_package}" "${proto_prefix}" ${ARGN})
  # <name>_DIR wins over PATHS.
  unset(${name}_DIR)
  unset(${name}_DIR CACHE)
  find_package(${name} ${proto_args} BYPASS_PROVIDER)
endmacro()

macro(proto_find_package name)
  set(proto_args ${ARGN})
  proto_lookup("${name}" FALSE)
  if(proto_package)
    proto_log("built copy" ${name} ${ARGN})
    proto_find_built_copy(${name} ${ARGN})
  elseif("${name}" IN_LIST PROTO_SYSTEM)
    proto_log("system" ${name} ${ARGN})
    proto_unhide()
    find_package(${name} ${proto_args} BYPASS_PROVIDER)
  elseif(NOT "OPTIONAL" IN_LIST proto_args AND ("REQUIRED" IN_LIST proto_args
      OR CMAKE_FIND_REQUIRED OR CMAKE_REQUIRE_FIND_PACKAGE_${name}))
    proto_log("ERROR" ${name} ${ARGN})
    message(FATAL_ERROR
      "${PROJECT_NAME} requires the package '${name}', which is not declared.")
  else()
    proto_log("not found" ${name} ${ARGN})
    proto_hide("${name}" ${ARGN})
  endif()
endmacro()

macro(proto_fetch_content name)
  proto_lookup("${name}" TRUE)
  if(proto_package)
    proto_log("built copy (FetchContent)" ${name})
    proto_find_built_copy(${proto_package} REQUIRED)
    FetchContent_SetPopulated(${name})
  else()
    proto_log("ERROR (FetchContent)" ${name})
    message(FATAL_ERROR
      "${PROJECT_NAME} fetches '${name}' with FetchContent, which is not declared.")
  endif()
endmacro()

macro(proto_provide_dependency method)
  if("${method}" STREQUAL "FIND_PACKAGE")
    proto_find_package(${ARGN})
  else()
    proto_fetch_content(${ARGN})
  endif()
endmacro()

cmake_language(SET_DEPENDENCY_PROVIDER proto_provide_dependency
  SUPPORTED_METHODS FIND_PACKAGE FETCHCONTENT_MAKEAVAILABLE_SERIAL)
