# PROTOTYPE recipe. FuzzTest's root CMakeLists.txt always fetches ANTLR, which
# only grammar_codegen/ uses: a generator that turns .g4 files into headers. The
# recipe takes the library directories and leaves out that one,
# fuzztest/grammars/, which runs the generator, and tools/.
include("${fuzztest_SOURCE_DIR}/cmake/FuzzTestHelpers.cmake")
include("${fuzztest_SOURCE_DIR}/cmake/CompatibilityModeLinkLibFuzzer.cmake")
foreach(directory common fuzztest fuzztest/internal fuzztest/internal/domains)
  add_subdirectory("${fuzztest_SOURCE_DIR}/${directory}" "upstream/${directory}")
endforeach()

# The targets are called fuzztest_<x>, with an alias fuzztest::<x>. Without this
# they would be exported as fuzztest::fuzztest_<x>.
proto_library_targets(targets)
foreach(target IN LISTS targets)
  # Not REGEX REPLACE: it would take both prefixes off fuzztest_fuzztest_macros.
  string(LENGTH "fuzztest_" prefix_length)
  string(SUBSTRING "${target}" ${prefix_length} -1 export_name)
  set_target_properties(${target} PROPERTIES EXPORT_NAME "${export_name}")
endforeach()
