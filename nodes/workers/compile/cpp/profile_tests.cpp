#include "algoos/worker/compile_service.hpp"
#include "compiler_profiles.hpp"
#include <filesystem>
#include <fstream>
#include <iostream>
#include <map>
#include <stdexcept>
#include <unistd.h>

int main() try {
  namespace fs=std::filesystem;
  const auto root=fs::temp_directory_path()/("algoos-profiles-"+std::to_string(getpid()));
  fs::create_directories(root);
  algoos::worker::CompileService::Config config;
  config.work_root=root.string();
  algoos::worker::CompileService cpp(config);
  config.compiler="/usr/bin/gcc";
  algoos::worker::CompileService c(config);
  const std::map<std::string,std::string> macros{
    {"c90",""},{"c99","199901"},{"c11","201112"},{"c17","201710"},{"c23","202311"},
    {"c++98","199711"},{"c++03","199711"},{"c++11","201103"},{"c++14","201402"},
    {"c++17","201703"},{"c++20","202002"},{"c++23","202302"}};
  for (const auto& [key,value] : profiles) {
    auto dialect=value.second[0].substr(5);
    if (dialect.starts_with("gnu")) dialect.replace(0,3,"c");
    const bool is_c=value.first=="gcc";
    const std::string symbol=is_c?"__STDC_VERSION__":"__cplusplus";
    const auto expected=macros.at(dialect);
    const auto path=root/"source";
    std::ofstream source(path);
    if (expected.empty()) source<<"#ifdef "<<symbol;
    else source<<"#if "<<symbol<<" != "<<expected<<"L";
    source<<"\n#error wrong_standard\n#endif\nint main(void) { return 0; }\n";
    source.close();
    algoos::protocol::CompileSpec spec;
    spec.source_hash="sha256:"+std::string(64,'a');
    spec.compiler_profile=key;
    spec.compiler=is_c?"/usr/bin/gcc":"/usr/bin/g++";
    spec.source=path.string();
    spec.output_dir=(root/key).string();
    spec.platform="linux-x86_64";
    spec.flags=value.second;
    spec.limits={10000,30000,512LL<<20,1LL<<20};
    const auto result=(is_c?c:cpp).compile(spec);
    if (result.status!="COMPILED")
      throw std::runtime_error(key+": "+result.stderr_tail+" "+result.detail);
  }
  fs::remove_all(root);
  std::cout<<profiles.size()<<" native language-standard profiles passed\n";
  return 0;
} catch (const std::exception& e) { std::cerr<<e.what()<<'\n'; return 1; }
