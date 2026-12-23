#include "solver.hpp"
#include <algorithm>
#include <cmath>
#include <limits>
#include <functional>
#include <map>
#include <random>
#include <stdexcept>

namespace algoos::planning {
namespace {
struct Cache {
  std::map<std::string,std::pair<double,size_t>> entries;
  size_t clock{0};
  double bytes{0};
  void touch(const Object& object,double capacity) {
    if (object.bytes>capacity) return;
    auto it=entries.find(object.hash);
    if (it!=entries.end()) { it->second.second=++clock; return; }
    while (bytes+object.bytes>capacity && !entries.empty()) {
      auto oldest=std::ranges::min_element(entries,{},[](const auto& entry) { return entry.second.second; });
      bytes-=oldest->second.first;
      entries.erase(oldest);
    }
    entries.emplace(object.hash,std::pair{object.bytes,++clock});
    bytes+=object.bytes;
  }
};
struct Node {
  std::vector<double> slots;
  double network_free{0},cache_time{0};
  Cache cache;
};
struct Choice {
  size_t machine{0},slot{0};
  double start{0},finish{std::numeric_limits<double>::infinity()},bytes{0},network_free{0};
};
}

Simulation simulate(const Input& input,Plan& plan,bool greedy) {
  std::vector<Node> nodes;
  for (const auto& m : input.machines) {
    Node n{std::vector<double>(m.slots,0),0,0,{}};
    for (const auto& object : m.cached) n.cache.touch(object,m.cache_bytes);
    nodes.push_back(std::move(n));
  }
  std::map<std::string,double> finished;
  Simulation result;
  for (size_t i=0;i<input.tasks.size();++i) {
    const auto& task=input.tasks[i];
    double ready=task.arrival_ms;
    for (const auto& dependency : task.dependencies) ready=std::max(ready,finished.at(dependency));
    Choice choice;
    for (size_t j=0;j<nodes.size();++j) {
      if (!greedy && plan[i]!=j) continue;
      const auto& machine=input.machines[j];
      if (!compatible(machine,task)) continue;
      const auto& node=nodes[j];
      const auto slot=std::ranges::min_element(node.slots);
      const double start=std::max({ready,*slot,node.cache_time});
      double bytes=0;
      for (const auto& object : task.objects)
        if (!node.cache.entries.contains(object.hash)) bytes+=object.bytes;
      // A slot is reserved during transfer, sharing the node's inbound link.
      const double network_done=bytes>0 ? std::max(start,node.network_free)+
        0.008*bytes/machine.mbps+machine.rtt_ms : start;
      const double finish=network_done+task.cpu_ms/machine.speed;
      if (finish<choice.finish) choice={j,static_cast<size_t>(slot-node.slots.begin()),start,finish,bytes,network_done};
    }
    if (!std::isfinite(choice.finish)) throw std::runtime_error("infeasible plan or overflowing cost");
    plan[i]=choice.machine;
    auto& node=nodes[choice.machine];
    node.slots[choice.slot]=choice.finish;
    // Downloads on a node are serialized. Other nodes have independently calibrated rates.
    if (choice.bytes>0) node.network_free=choice.network_free;
    node.cache_time=choice.network_free;
    for (const auto& object : task.objects) node.cache.touch(object,input.machines[choice.machine].cache_bytes);
    finished[task.id]=choice.finish;
    result.makespan_ms=std::max(result.makespan_ms,choice.finish);
    result.download_bytes+=choice.bytes;
    result.tasks.push_back({choice.start,choice.finish,choice.bytes});
  }
  return result;
}

void choose_pool_roles(Input& input) {
  std::vector<size_t> flexible;
  size_t configurations=1;
  for (size_t i=0;i<input.machines.size();++i) {
    const auto& m=input.machines[i];
    if (m.role!="auto") continue;
    if (configurations>4096/m.allowed_roles.size())
      throw std::runtime_error("pool configuration search exceeds 4096; fix some machine roles");
    configurations*=m.allowed_roles.size();
    flexible.push_back(i);
  }
  if (flexible.empty()) return;
  auto machines=input.machines;
  double best=std::numeric_limits<double>::infinity();
  std::function<void(size_t)> visit=[&](size_t depth) {
    if (depth<flexible.size()) {
      auto& machine=input.machines[flexible[depth]];
      for (const auto& role : machine.allowed_roles) { machine.role=role; visit(depth+1); }
      return;
    }
    for (const auto& task : input.tasks)
      if (std::ranges::none_of(input.machines,[&](const Machine& m) { return compatible(m,task); })) return;
    Plan plan(input.tasks.size());
    const double cost=simulate(input,plan,true).makespan_ms;
    if (cost<best) { best=cost; machines=input.machines; }
  };
  visit(0);
  if (!std::isfinite(best)) throw std::runtime_error("no feasible pool role configuration");
  input.machines=std::move(machines);
}

Plan solve(const Input& input,bool anneal,uint32_t seed,size_t iterations) {
  Plan best(input.tasks.size());
  double best_cost=simulate(input,best,true).makespan_ms;
  if (!anneal || iterations==0) return best;
  auto current=best;
  double cost=best_cost;
  const double initial=std::max(1.0,cost*0.1);
  std::vector<std::vector<size_t>> compatible(input.tasks.size());
  for (size_t i=0;i<input.tasks.size();++i) {
    const auto& t=input.tasks[i];
    for (size_t j=0;j<input.machines.size();++j) {
      const auto& m=input.machines[j];
      if (algoos::planning::compatible(m,t)) compatible[i].push_back(j);
    }
  }
  std::mt19937 rng(seed);
  for (size_t step=0;step<iterations;++step) {
    auto next=current;
    const size_t i=std::uniform_int_distribution<size_t>(0,next.size()-1)(rng);
    const auto& candidates=compatible[i];
    next[i]=candidates[std::uniform_int_distribution<size_t>(0,candidates.size()-1)(rng)];
    const double value=simulate(input,next,false).makespan_ms;
    const double fraction=static_cast<double>(step)/static_cast<double>(std::max<size_t>(1,iterations-1));
    const double temperature=initial*std::pow(0.001,fraction);
    if (value<=cost || std::generate_canonical<double,32>(rng)<std::exp((cost-value)/temperature)) {
      current=std::move(next);
      cost=value;
      if (cost<best_cost) { best=current; best_cost=cost; }
    }
  }
  return best;
}
}
