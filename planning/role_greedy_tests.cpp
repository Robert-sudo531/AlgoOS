#include "role_greedy.hpp"
#include "algoos/protocol/json.hpp"
#include <algorithm>
#include <cmath>
#include <chrono>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <set>
#include <stdexcept>

using namespace algoos::planning::roles;
using algoos::protocol::Json;
namespace {
int checks=0;
void check(bool yes,const char* name){++checks;if(!yes)throw std::runtime_error(name);}
void near(double a,double b,const char* name){check(std::abs(a-b)<1e-6*std::max({1.0,std::abs(a),std::abs(b)}),name);}
template<class F>void rejected(F f,const char* name){bool bad=false;try{f();}catch(const InputError&){bad=true;}check(bad,name);}
struct Temp{
  std::filesystem::path dir=std::filesystem::temp_directory_path()/std::filesystem::path("algoos-greedy-"+std::to_string(std::chrono::steady_clock::now().time_since_epoch().count()));
  Temp(){std::filesystem::create_directory(dir);}~Temp(){std::error_code e;std::filesystem::remove_all(dir,e);}
};
GreedyOptions small(std::string variant="best"){GreedyOptions o;o.variant=variant;o.evaluations_per_variant=10;o.refinement_rounds=2;return o;}
Input tiny(const std::filesystem::path& base){
  auto x=read_input((base/"role_input_evaluation.json").string());
  for(auto& q:x.problems){q.expected_submissions=2;q.test_case_count=2;}
  return x;
}
void invariants(const Input& x,const GreedyResult& r){
  check(r.status=="ready"&&r.evaluation.has_value(),"fully evaluated plan ready");check(!r.candidate.example_only,"generated plan is not a hand example");
  check(r.candidate.algorithm=="greedy"&&r.candidate.seed==0,"greedy provenance without random search");
  check(r.candidate.status=="ready"&&r.candidate.has_estimated_metrics,"ready metadata accompanies prediction");
  check(r.candidate.machines.size()==x.machines.size(),"fixed infrastructure and all input hosts retained");
  std::set<std::string> ids,roles;
  for(const auto& mp:r.candidate.machines){const auto& m=*std::find_if(x.machines.begin(),x.machines.end(),[&](const auto& a){return a.id==mp.machine_id;});
    check(mp.fixed_roles==m.fixed_roles,"control/data fixed positions unchanged");
    double cpu=0;int64_t ram=0,cache=0;
    for(const auto& a:mp.allocations){cpu+=a.cpu_cores;ram+=a.memory_bytes;cache+=a.cache_bytes;roles.insert(a.role);
      check(ids.insert(a.node_id).second&&a.node_id.size()<=64&&a.node_id.starts_with(a.role+"-"),"unique role instance identity");
      check(std::find(m.allowed_roles.begin(),m.allowed_roles.end(),a.role)!=m.allowed_roles.end(),"only allowed execution roles");
      check(a.cpu_cores>0&&a.cpu_cores<=a.slots&&a.slots<=1024,"positive quota and useful slot capacity");
      if(a.role=="compile")check(a.cache_bytes==0,"direct-read compiler receives no fictitious LocalCache");
    }
    check(cpu<=m.cpu_cores.value()-m.reserved_cpu_cores.value()+1e-9,"shared physical CPU budget");
    check(ram<=m.memory_bytes.value()-m.reserved_memory_bytes.value(),"shared physical RAM budget");
    check(cache<=m.cache_bytes.value_or(0),"shared disk cache budget");
  }
  auto inspected=inspect_candidate(x,r.candidate);check(inspected.status=="model_ready","independent P2 resource validation");
  auto repeated=evaluate(x,r.candidate);check(repeated.status=="evaluated","independent P3.1 re-evaluation");
  near(repeated.makespan_ms.value(),r.evaluation->makespan_ms.value(),"reported prediction matches common evaluator");
  check(repeated.download_bytes==r.evaluation->download_bytes,"download estimate preserved");
  for(const auto& v:r.variants){check(v.evaluations<=r.options.evaluations_per_variant,"per-variant budget enforced");check(v.evaluations==v.trials.size(),"all evaluations recorded");
    if(v.best){check(v.best->makespan_ms.value()<=v.initial->makespan_ms.value(),"greedy refinement never worsens its seed");check(r.evaluation->makespan_ms.value()<=v.best->makespan_ms.value(),"best selects by common makespan");}
  }
}
}  // namespace

int main(int argc,char** argv)try{
  check(argc==2,"examples path required");std::filesystem::path base(argv[1]);Temp temp;
  auto x=tiny(base);auto result=solve_roles_greedy(x,small());invariants(x,result);
  check(result.variants.size()==3,"three distinct construction variants compared");
  bool multi=false;for(const auto& m:result.candidate.machines)multi=multi||m.allocations.size()>1;
  check(multi,"three execution roles use only two eligible machines");
  check(result.candidate.iterations==static_cast<int64_t>(result.evaluations),"iterations records actual evaluation count");
  auto wire=greedy_plan_json(result);auto j=Json::parse(wire);json_object* v=nullptr;
  check(!json_object_object_get_ex(j.get(),"assignments",&v),"new plan has no real task placements");
  auto file=temp.dir/"deployment_plan.json";{std::ofstream f(file);f<<wire;}
  auto parsed=read_candidate(file.string());check(parsed.status=="ready"&&!parsed.example_only,"generated v2 output round-trips through C++ reader");
  near(evaluate(x,parsed).makespan_ms.value(),result.evaluation->makespan_ms.value(),"serialized output re-evaluates identically");
  auto again=solve_roles_greedy(x,small());check(greedy_plan_json(again)==wire,"deterministic plan with fixed inputs and budgets");
  check(greedy_report_json(again)==greedy_report_json(result),"deterministic comparison report");

  for(auto name:{"balanced","compute_first","network_first"}){auto o=small(name);o.evaluations_per_variant=1;auto one=solve_roles_greedy(x,o);invariants(x,one);
    check(one.variants.size()==1&&one.evaluations==1,"one evaluation budget still yields its feasible seed");check(one.candidate.variant==name,"selected variant provenance");}
  auto o=small();o.construction_steps=1;auto capped=solve_roles_greedy(x,o);
  check(capped.status=="search_limit"&&capped.candidate.status=="draft"&&!capped.evaluation,"bounded cover failure is not proof of infeasibility");
  o=small();o.evaluator.max_operations=1;auto limited=solve_roles_greedy(x,o);
  check(limited.status=="model_limit"&&!limited.evaluation&&limited.evaluations==0,"large scenarios rejected before repeated evaluation");
  o=small();o.evaluator.max_dispatch_comparisons=0;limited=solve_roles_greedy(x,o);
  check(limited.status=="model_limit"&&!limited.evaluation,"evaluator cannot emit partial metrics as ready");
  check(greedy_plan_json(limited).find("\"draft\"")!=std::string::npos,"model-limited output remains a draft");

  auto partial=read_input((base/"role_input_partial.json").string());auto missing=solve_roles_greedy(partial,small());
  check(missing.status=="needs_information"&&!missing.inspection.missing_fields.empty()&&missing.evaluations==0,"incomplete hard or cost inputs never filled with defaults");
  auto old=read_input((base/"role_input_multi_role.json").string());missing=solve_roles_greedy(old,small());
  check(missing.status=="needs_information"&&missing.evaluations==0,"missing S3 object sizes block predictions consistently with P3.1");
  auto uncertain=x;for(auto& q:uncertain.problems)q.expected_submissions.reset();for(auto& m:uncertain.machines)m.allowed_roles.clear();
  auto undecided=solve_roles_greedy(uncertain,small());check(undecided.status=="needs_information"&&!undecided.evaluation,"unknown future demand cannot prove a required-role placement infeasible");
  auto unknown_cache=x;unknown_cache.machines[2].cache_bytes.reset();auto conservative=solve_roles_greedy(unknown_cache,small());invariants(unknown_cache,conservative);
  check(!conservative.evaluation->inspection.assumptions.empty(),"conservative cache assumption retained in generated output");

  // Each host can individually run every role, but three one-slot RAM
  // reservations cannot fit two machines. Full minimal-cover search proves it.
  auto cramped=x;
  for(size_t i=2;i<cramped.machines.size();++i){auto& m=cramped.machines[i];m.allowed_roles={"compile","eval","special"};m.memory_bytes=100;m.reserved_memory_bytes=0;}
  for(auto& q:cramped.problems){q.compile.memory_bytes=100;q.eval.memory_bytes=100;if(q.special)q.special->memory_bytes=100;}
  check(inspect_evaluation_input(cramped).status=="model_ready","per-role feasibility alone does not prove a joint cover");
  auto impossible=solve_roles_greedy(cramped,small());check(impossible.status=="infeasible"&&!impossible.evaluation,"exhaustive RAM cover failure is reported as infeasible");
  cramped.machines[3].allowed_roles.clear();impossible=solve_roles_greedy(cramped,small());check(impossible.status=="infeasible","single insufficient mixed-role host rejected");

  // Only one machine has 0.2 free CPU cores. Tiny positive shares are legal;
  // a fixed 0.5-core lower bound would incorrectly reject this case.
  auto fractional=x;fractional.machines[2].allowed_roles={"compile","eval","special"};fractional.machines[3].allowed_roles.clear();
  fractional.machines[2].cpu_cores=1;fractional.machines[2].reserved_cpu_cores=0.8;
  auto f=solve_roles_greedy(fractional,small());invariants(fractional,f);
  check(f.candidate.machines.size()==fractional.machines.size(),"fractional role cover retained");

  auto empty=x;for(auto& q:empty.problems){q.expected_submissions=0;q.artifacts.reset();}auto idle=solve_roles_greedy(empty,small());
  invariants(empty,idle);near(idle.evaluation->makespan_ms.value(),0,"zero-demand scenario needs no workers");
  for(const auto& m:idle.candidate.machines)check(m.allocations.empty(),"no fictitious zero-demand roles");
  auto normal=x;normal.problems.erase(normal.problems.begin()+1);normal.problem_count=1;auto n=solve_roles_greedy(normal,small());invariants(normal,n);
  for(const auto& m:n.candidate.machines)for(const auto& a:m.allocations)check(a.role!="special","normal workload does not reserve checker roles");

  auto tradeoff=normal;
  for(size_t i=2;i<tradeoff.machines.size();++i)tradeoff.machines[i].allowed_roles={"compile","eval"};
  tradeoff.machines[2].cpu_cores=8;tradeoff.machines[2].cpu_score=10;tradeoff.machines[2].bandwidth_mbps=10;
  tradeoff.machines[3].cpu_score=1;tradeoff.machines[3].bandwidth_mbps=1000;
  auto seed_only=small();seed_only.evaluations_per_variant=1;
  auto compared=solve_roles_greedy(tradeoff,seed_only);invariants(tradeoff,compared);
  std::set<std::string> fingerprints;for(const auto& v:compared.variants)fingerprints.insert(v.best->configuration_sha256);
  check(fingerprints.size()>=2,"heterogeneous CPU/network scenario exercises genuinely different constructions");
  check(compared.variants[0].best->makespan_ms!=compared.variants[1].best->makespan_ms||compared.variants[1].best->makespan_ms!=compared.variants[2].best->makespan_ms,"different construction choices can change the common forecast");

  auto long_ids=x;long_ids.machines[2].id=std::string(64,'a');long_ids.machines[3].id=std::string(64,'b');
  invariants(long_ids,solve_roles_greedy(long_ids,small()));
  o=small();o.variant="anneal";rejected([&]{solve_roles_greedy(x,o);},"P3.3 annealing not smuggled into this entry");
  o=small();o.evaluations_per_variant=0;rejected([&]{solve_roles_greedy(x,o);},"empty budget invalid");
  o.evaluations_per_variant=513;rejected([&]{solve_roles_greedy(x,o);},"excess evaluation budget invalid");
  std::cout<<"P3.2 role-greedy checks passed: "<<checks<<"\n";return 0;
}catch(const std::exception& e){std::cerr<<"P3.2 role-greedy failure: "<<e.what()<<'\n';return 1;}
