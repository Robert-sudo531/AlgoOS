cmake_minimum_required(VERSION 3.28)
project(algoos_runner LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 23)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)
set(CMAKE_EXPORT_COMPILE_COMMANDS ON)

if(NOT CMAKE_BUILD_TYPE)
  set(CMAKE_BUILD_TYPE RelWithDebInfo)
endif()

option(ALGOOS_SANITIZE "Build with ASan/UBSan" OFF)
option(ALGOOS_BUILD_TESTS "Build unit tests" ON)

find_package(PkgConfig REQUIRED)
pkg_check_modules(JSONC REQUIRED json-c)
pkg_check_modules(SECCOMP REQUIRED libseccomp)
find_package(Threads REQUIRED)

add_compile_options(-Wall -Wextra -Wpedantic -Wconversion -Wshadow -pipe)
add_compile_options(-O2 -march=native)
if(ALGOOS_SANITIZE)
  add_compile_options(-O1 -g -fsanitize=address,undefined -fno-omit-frame-pointer)
  add_link_options(-fsanitize=address,undefined)
endif()

# Generate the native allowlist from the same profiles used by the API.
get_filename_component(ALGOOS_PROJECT_ROOT "${CMAKE_CURRENT_SOURCE_DIR}/../../../.." ABSOLUTE)
set(policy_file "${ALGOOS_PROJECT_ROOT}/protocol/policy_v1.json")
set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${policy_file}")
file(READ "${policy_file}" policy)
string(JSON count LENGTH "${policy}" compiler_profiles)
math(EXPR last "${count} - 1")
set(entries "")
foreach(i RANGE ${last})
  string(JSON key MEMBER "${policy}" compiler_profiles ${i})
  string(JSON compiler GET "${policy}" compiler_profiles ${key} compiler)
  string(JSON flags_count LENGTH "${policy}" compiler_profiles ${key} flags)
  math(EXPR flags_last "${flags_count} - 1")
  set(flags "")
  foreach(j RANGE ${flags_last})
    string(JSON flag GET "${policy}" compiler_profiles ${key} flags ${j})
    string(APPEND flags "\"${flag}\",")
  endforeach()
  string(APPEND entries "{\"${key}\",{\"${compiler}\",{${flags}}}},\n")
endforeach()
configure_file(compiler_profiles.hpp.in compiler_profiles.hpp @ONLY)

add_library(algoos_core STATIC
  src/protocol/json.cpp
  src/protocol/messages.cpp
  src/protocol/digest.cpp
  src/sandbox/sandbox.cpp
  src/sandbox/classify.cpp
  src/runner/comparator.cpp
  src/worker/socket_server.cpp
  src/worker/cancel_registry.cpp
)
target_include_directories(algoos_core PUBLIC include ${JSONC_INCLUDE_DIRS} ${SECCOMP_INCLUDE_DIRS})
target_link_directories(algoos_core PUBLIC ${JSONC_LIBRARY_DIRS} ${SECCOMP_LIBRARY_DIRS})
target_link_libraries(algoos_core PUBLIC ${JSONC_LIBRARIES} ${SECCOMP_LIBRARIES} Threads::Threads)

set(ALGOOS_GENERATED_DIR "${CMAKE_CURRENT_BINARY_DIR}")
set(ALGOOS_WORKER_OUTPUT_DIR "${CMAKE_CURRENT_BINARY_DIR}")
foreach(role compile eval special)
  add_subdirectory("${CMAKE_CURRENT_SOURCE_DIR}/../../${role}/cpp"
                   "${CMAKE_CURRENT_BINARY_DIR}/workers/${role}")
endforeach()

if(ALGOOS_BUILD_TESTS)
  enable_testing()
  add_executable(algoos_core_tests "${ALGOOS_PROJECT_ROOT}/tests/native/core_tests.cpp")
  set_target_properties(algoos_core_tests PROPERTIES OUTPUT_NAME algoos-core-tests)
  target_link_libraries(algoos_core_tests PRIVATE algoos_core)
  add_test(NAME algoos_core COMMAND algoos-core-tests)
endif()
