# PROTOTYPE recipe. RE2's own target already has its source directory as an
# include path in the build tree, so the headers it does not install are there.
set(RE2_INSTALL OFF)
add_subdirectory("${re2_SOURCE_DIR}" upstream)
