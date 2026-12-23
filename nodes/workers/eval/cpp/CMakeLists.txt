add_executable(algoos_eval main.cpp eval_service.cpp)
target_include_directories(algoos_eval PRIVATE include "${ALGOOS_GENERATED_DIR}")
target_link_libraries(algoos_eval PRIVATE algoos_core)
set_target_properties(algoos_eval PROPERTIES
  OUTPUT_NAME algoos-eval
  RUNTIME_OUTPUT_DIRECTORY "${ALGOOS_WORKER_OUTPUT_DIR}")
