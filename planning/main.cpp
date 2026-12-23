#include "model.hpp"
#include "solver.hpp"
#include "role_model.hpp"
#include "role_evaluator.hpp"
#include "role_greedy.hpp"
#include "role_anneal.hpp"
#include <json-c/json.h>
#include <fstream>
#include <iostream>
#include <limits>
#include <stdexcept>

namespace {
size_t integer(const std::string& text) {
  if (text.empty() || text.find_first_not_of("0123456789")!=std::string::npos)
    throw std::runtime_error("expected nonnegative integer");
  return std::stoull(text);
}
void string_field(json_object* object,const char* key,const std::string& value) {
  json_object_object_add(object,key,json_object_new_string(value.c_str()));
}
}

int main(int argc,char** argv) try {
  using namespace algoos::planning;
  if (argc >= 2 && std::string(argv[1]) == "inspect")
    return algoos::planning::roles::inspect_cli(argc, argv);
  if (argc >= 2 && std::string(argv[1]) == "evaluate")
    return algoos::planning::roles::evaluate_cli(argc, argv);
  if (argc >= 2 && std::string(argv[1]) == "roles-greedy")
    return algoos::planning::roles::roles_greedy_cli(argc, argv);
  if (argc >= 2 && std::string(argv[1]) == "roles-anneal")
    return algoos::planning::roles::roles_anneal_cli(argc, argv);
  if (argc<2) throw std::runtime_error("usage: algoos-plan inspect|evaluate|roles-greedy|roles-anneal --input role_input.json [options]; or legacy greedy|anneal [seed] [--input file.json] [--iterations N] [--json]");
  std::string mode=argv[1],path;
  uint32_t seed=1;
  size_t iterations=1000;
  bool json=false;
  if (mode!="greedy" && mode!="anneal") throw std::runtime_error("unknown algorithm");
  for (int i=2;i<argc;++i) {
    std::string arg=argv[i];
    if (arg=="--json") { json=true; continue; }
    if (arg=="--input" || arg=="--iterations" || arg=="--seed") {
      if (++i==argc) throw std::runtime_error("missing option value");
      if (arg=="--input") path=argv[i];
      else if (arg=="--iterations") iterations=integer(argv[i]);
      else {
        const auto value=integer(argv[i]);
        if (value>std::numeric_limits<uint32_t>::max()) throw std::runtime_error("seed out of range");
        seed=static_cast<uint32_t>(value);
      }
    } else {
      const auto value=integer(arg);
      if (value>std::numeric_limits<uint32_t>::max()) throw std::runtime_error("seed out of range");
      seed=static_cast<uint32_t>(value);
    }
  }
  Input input=path.empty()?read_interactive():read_json(path);
  choose_pool_roles(input);
  Plan plan=solve(input,mode=="anneal",seed,iterations);
  const auto result=simulate(input,plan,false);
  std::cerr<<"estimated_makespan_ms "<<result.makespan_ms<<" download_bytes "<<result.download_bytes<<'\n';
  if (!json) {
    for (const auto& task : input.tasks)
      if (!task.source_hash.empty()) throw std::runtime_error("use --json for source-specific plans");
    std::cout<<"problem_id\ttest_id\tnode_id\n";
    for (size_t i=0;i<input.tasks.size();++i) {
      const auto& t=input.tasks[i];
      if (t.role!="eval") continue;
      std::cout<<t.problem<<'\t'<<t.test<<'\t'<<input.machines[plan[i]].name<<'\n';
    }
    return 0;
  }
  auto* output=json_object_new_object();
  json_object_object_add(output,"version",json_object_new_int(1));
  string_field(output,"algorithm",mode);
  json_object_object_add(output,"seed",json_object_new_int64(seed));
  json_object_object_add(output,"iterations",json_object_new_int64(static_cast<int64_t>(iterations)));
  json_object_object_add(output,"estimated_makespan_ms",json_object_new_double(result.makespan_ms));
  json_object_object_add(output,"estimated_download_bytes",json_object_new_double(result.download_bytes));
  if (!input.snapshot_json.empty())
    json_object_object_add(output,"input",json_tokener_parse(input.snapshot_json.c_str()));
  auto* assignments=json_object_new_array();
  json_object_object_add(output,"assignments",assignments);
  auto* machines=json_object_new_array();
  json_object_object_add(output,"machines",machines);
  for (const auto& m : input.machines) {
    auto* item=json_object_new_object();
    string_field(item,"node_id",m.name); string_field(item,"role",m.role);
    json_object_object_add(item,"slots",json_object_new_int64(static_cast<int64_t>(m.slots)));
    json_object_array_add(machines,item);
  }
  for (size_t i=0;i<input.tasks.size();++i) {
    const auto& t=input.tasks[i];
    auto* item=json_object_new_object();
    string_field(item,"task_id",t.id); string_field(item,"problem_id",t.problem);
    string_field(item,"test_id",t.test); string_field(item,"role",t.role);
    string_field(item,"source_hash",t.source_hash); string_field(item,"node_id",input.machines[plan[i]].name);
    json_object_object_add(item,"start_ms",json_object_new_double(result.tasks[i].start_ms));
    json_object_object_add(item,"finish_ms",json_object_new_double(result.tasks[i].finish_ms));
    json_object_object_add(item,"download_bytes",json_object_new_double(result.tasks[i].download_bytes));
    json_object_array_add(assignments,item);
  }
  std::cout<<json_object_to_json_string_ext(output,JSON_C_TO_STRING_PRETTY)<<'\n';
  json_object_put(output);
  return 0;
} catch (const std::exception& error) {
  std::cerr<<error.what()<<'\n';
  return 1;
}
