add_executable(algoos_compile main.cpp compile_service.cpp)
target_include_directories(algoos_compile PRIVATE include "${ALGOOS_GENERATED_DIR}")
target_link_libraries(algoos_compile PRIVATE algoos_core)
set_target_properties(algoos_compile PROPERTIES
  OUTPUT_NAME algoos-compile
  RUNTIME_OUTPUT_DIRECTORY "${ALGOOS_WORKER_OUTPUT_DIR}")
if(ALGOOS_BUILD_TESTS)
  add_executable(algoos-profile-tests profile_tests.cpp compile_service.cpp)
  target_include_directories(algoos-profile-tests PRIVATE include "${ALGOOS_GENERATED_DIR}")
  target_link_libraries(algoos-profile-tests PRIVATE algoos_core)
  add_test(NAME algoos_compiler_profiles COMMAND algoos-profile-tests)
endif()
