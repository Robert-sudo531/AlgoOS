add_executable(algoos_special main.cpp special_service.cpp)
target_include_directories(algoos_special PRIVATE include "${ALGOOS_GENERATED_DIR}")
target_link_libraries(algoos_special PRIVATE algoos_core)
set_target_properties(algoos_special PROPERTIES
  OUTPUT_NAME algoos-special
  RUNTIME_OUTPUT_DIRECTORY "${ALGOOS_WORKER_OUTPUT_DIR}")
