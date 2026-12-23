#include "model.hpp"
#include <json-c/json.h>

#include <algorithm>
#include <cmath>
#include <fstream>
#include <iostream>
#include <map>
#include <memory>
#include <regex>
#include <set>
#include <stdexcept>

namespace algoos::planning {
namespace {
using Json = json_object*;
Json field(Json value, const char* key, bool required = true) {
  Json item = nullptr;
  if (!json_object_object_get_ex(value, key, &item) && required)
    throw std::runtime_error(std::string("missing field: ") + key);
  return item;
}
std::string text(Json value, const char* key, const std::string& fallback = "") {
  auto item = field(value, key, false);
  if (!item) return fallback;
  if (!json_object_is_type(item, json_type_string)) throw std::runtime_error(std::string("expected string: ") + key);
  return json_object_get_string(item);
}
double number(Json value, const char* key, double fallback) {
  auto item = field(value, key, false);
  if (!item) return fallback;
  if (!json_object_is_type(item, json_type_double) && !json_object_is_type(item, json_type_int))
    throw std::runtime_error(std::string("expected number: ") + key);
  return json_object_get_double(item);
}
std::vector<Json> array(Json value, const char* key, bool required = false) {
  auto item = field(value,key,required);
  if (!item) return {};
  if (!json_object_is_type(item,json_type_array)) throw std::runtime_error(std::string("expected array: ") + key);
  std::vector<Json> result;
  for (size_t i=0;i<json_object_array_length(item);++i) result.push_back(json_object_array_get_idx(item,i));
  return result;
}
std::vector<Object> objects(Json value, const char* key) {
  std::vector<Object> result;
  for (auto item : array(value,key))
    result.push_back({text(item,"hash"),number(item,"bytes",-1)});
  return result;
}
bool valid_number(double value) { return std::isfinite(value) && value >= 0; }
bool valid_role(const std::string& role) { return role=="compile" || role=="eval" || role=="special"; }
}

Input read_json(const std::string& path) {
  std::unique_ptr<json_object,decltype(&json_object_put)> root(json_object_from_file(path.c_str()),json_object_put);
  if (!root || !json_object_is_type(root.get(),json_type_object)) throw std::runtime_error("invalid JSON input");
  Input input;
  input.snapshot_json=json_object_to_json_string_ext(root.get(),JSON_C_TO_STRING_PLAIN);
  for (auto item : array(root.get(),"machines",true)) {
    const double slots = number(item,"slots",1);
    if (!valid_number(slots) || slots < 1 || slots > 1024 || std::floor(slots)!=slots)
      throw std::runtime_error("invalid machine slots");
    input.machines.push_back({text(item,"name"),text(item,"role","eval"),static_cast<size_t>(slots),
      number(item,"speed",1),number(item,"mbps",1000),number(item,"rtt_ms",0),
      number(item,"memory_bytes",1e18),number(item,"cache_bytes",0),objects(item,"cached"),{}});
    for (auto role : array(item,"allowed_roles")) {
      if (!json_object_is_type(role,json_type_string)) throw std::runtime_error("invalid allowed role");
      input.machines.back().allowed_roles.emplace_back(json_object_get_string(role));
    }
  }
  for (auto item : array(root.get(),"tasks",true)) {
    Task task{text(item,"id"),text(item,"problem_id"),text(item,"test_id"),text(item,"role","eval"),
      text(item,"source_hash"),number(item,"cpu_ms",0),number(item,"memory_bytes",0),
      number(item,"arrival_ms",0),objects(item,"objects"),{}};
    for (auto dependency : array(item,"dependencies")) {
      if (!json_object_is_type(dependency,json_type_string)) throw std::runtime_error("invalid dependency");
      task.dependencies.emplace_back(json_object_get_string(dependency));
    }
    input.tasks.push_back(std::move(task));
  }
  validate_and_order(input);
  return input;
}

Input read_interactive() {
  Input input;
  int count;
  std::cerr << "Machine count, then: node slots relative_speed Mbit/s RTT_ms\n";
  if (!(std::cin>>count) || count<1 || count>4096) throw std::runtime_error("invalid machine count");
  for (int i=0;i<count;++i) {
    Machine m;
    if (!(std::cin>>m.name>>m.slots>>m.speed>>m.mbps>>m.rtt_ms)) throw std::runtime_error("invalid machine");
    input.machines.push_back(std::move(m));
  }
  std::cerr << "Task count, then: problem_id test_id reference_CPU_ms transfer_bytes\n";
  if (!(std::cin>>count) || count<1 || count>100000) throw std::runtime_error("invalid task count");
  for (int i=0;i<count;++i) {
    Task t;
    double bytes;
    if (!(std::cin>>t.problem>>t.test>>t.cpu_ms>>bytes)) throw std::runtime_error("invalid task");
    t.id=t.problem+"/"+t.test;
    t.objects.push_back({t.id+"/input",bytes});
    input.tasks.push_back(std::move(t));
  }
  validate_and_order(input);
  return input;
}

bool compatible(const Machine& machine, const Task& task) {
  const bool role=machine.role==task.role || (machine.role=="auto" &&
    std::ranges::find(machine.allowed_roles,task.role)!=machine.allowed_roles.end());
  return role && task.memory_bytes<=machine.memory_bytes/static_cast<double>(machine.slots);
}

void validate_and_order(Input& input) {
  if (input.machines.empty() || input.machines.size()>4096 || input.tasks.empty() || input.tasks.size()>100000)
    throw std::runtime_error("invalid input size");
  std::map<std::string,double> object_sizes;
  auto validate_objects = [&](const std::vector<Object>& values) {
    std::set<std::string> ids;
    for (const auto& object : values) {
      if (object.hash.empty() || !valid_number(object.bytes) || !ids.insert(object.hash).second)
        throw std::runtime_error("invalid or duplicate object");
      auto [it,inserted]=object_sizes.emplace(object.hash,object.bytes);
      if (!inserted && it->second!=object.bytes) throw std::runtime_error("inconsistent object size");
    }
  };
  std::set<std::string> names;
  const std::regex identifier("[A-Za-z0-9_-]{1,64}");
  for (const auto& m : input.machines) {
    if (!std::regex_match(m.name,identifier) || !names.insert(m.name).second || (!valid_role(m.role) && m.role!="auto") ||
        m.slots<1 || m.slots>1024 || !valid_number(m.speed) || m.speed==0 ||
        !valid_number(m.mbps) || m.mbps==0 || !valid_number(m.rtt_ms) ||
        !valid_number(m.memory_bytes) || m.memory_bytes==0 || !valid_number(m.cache_bytes))
      throw std::runtime_error("invalid machine: "+m.name);
    std::set<std::string> allowed;
    for (const auto& role : m.allowed_roles)
      if (!valid_role(role) || !allowed.insert(role).second) throw std::runtime_error("invalid allowed role");
    if (m.role=="auto" && allowed.empty()) throw std::runtime_error("auto machine needs allowed_roles");
    validate_objects(m.cached);
    double used=0;
    for (const auto& object : m.cached) used+=object.bytes;
    if (used>m.cache_bytes) throw std::runtime_error("initial cache exceeds machine capacity");
  }
  std::map<std::string,size_t> indices;
  std::set<std::tuple<std::string,std::string,std::string>> targets;
  for (size_t i=0;i<input.tasks.size();++i) {
    const auto& t=input.tasks[i];
    if (t.id.empty() || !indices.emplace(t.id,i).second || t.problem.empty() ||
        !valid_role(t.role) || !valid_number(t.cpu_ms) || !valid_number(t.memory_bytes) ||
        !valid_number(t.arrival_ms) || t.problem.size()>64 || t.problem.find_first_of("\t\r\n")!=std::string::npos ||
        t.test.size()>64 || t.test.find_first_of(":\t\r\n")!=std::string::npos ||
        (!t.source_hash.empty() && !std::regex_match(t.source_hash,std::regex("sha256:[0-9a-f]{64}"))) ||
        (t.role=="eval" && t.test.empty()) ||
        (t.role=="eval" && !targets.emplace(t.problem,t.test,t.source_hash).second))
      throw std::runtime_error("invalid or duplicate task: "+t.id);
    validate_objects(t.objects);
    if (std::ranges::none_of(input.machines,[&](const Machine& m) {
      return compatible(m,t);
    })) throw std::runtime_error("no compatible machine: "+t.id);
  }
  std::vector<size_t> indegree(input.tasks.size());
  std::vector<std::vector<size_t>> children(input.tasks.size());
  for (size_t i=0;i<input.tasks.size();++i) {
    std::set<std::string> unique;
    for (const auto& dependency : input.tasks[i].dependencies) {
      if (!indices.contains(dependency) || !unique.insert(dependency).second)
        throw std::runtime_error("unknown or duplicate dependency: "+dependency);
      children[indices.at(dependency)].push_back(i);
      ++indegree[i];
    }
  }
  auto order = [&](size_t a,size_t b) {
    if (input.tasks[a].cpu_ms!=input.tasks[b].cpu_ms) return input.tasks[a].cpu_ms>input.tasks[b].cpu_ms;
    return input.tasks[a].id<input.tasks[b].id;
  };
  std::set<size_t,decltype(order)> ready(order);
  for (size_t i=0;i<indegree.size();++i) if (!indegree[i]) ready.insert(i);
  std::vector<Task> sorted;
  while (!ready.empty()) {
    const size_t i=*ready.begin();
    ready.erase(ready.begin());
    sorted.push_back(input.tasks[i]);
    for (size_t child : children[i]) if (--indegree[child]==0) ready.insert(child);
  }
  if (sorted.size()!=input.tasks.size()) throw std::runtime_error("cyclic task dependencies");
  input.tasks=std::move(sorted);
}
}
