#include "role_anneal.hpp"
#include "algoos/protocol/json.hpp"
#include <algorithm>
#include <chrono>
#include <cmath>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <limits>
#include <set>
#include <stdexcept>

using namespace algoos::planning::roles;
using algoos::protocol::Json;
namespace {
int checks=0;
void check(bool yes,const char* name){++checks;if(!yes)throw std::runtime_error(name);}
void near(double a,double b,const char* name){check(std::abs(a-b)<1e-6*std::max({1.0,std::abs(a),std::abs(b)}),name);}
template<class F>void rejected(F f,const char* name){bool bad=false;try{f();}catch(const InputError&){bad=true;}check(bad,name);}
struct Temp {
  std::filesystem::path dir=std::filesystem::temp_directory_path()/std::filesystem::path("algoos-sa-"+std::to_string(std::chrono::steady_clock::now().time_since_epoch().count()));
  Temp(){std::filesystem::create_directory(dir);}~Temp(){std::error_code e;std::filesystem::remove_all(dir,e);}
};
AnnealOptions options(){AnnealOptions o;o.iterations=80;o.trace=true;o.greedy.evaluations_per_variant=4;o.greedy.refinement_rounds=1;return o;}
size_t instances(const Candidate& c){size_t n=0;for(const auto& m:c.machines)n+=m.allocations.size();return n;}
int64_t slots(const Candidate& c){int64_t n=0;for(const auto& m:c.machines)for(const auto& a:m.allocations)n+=a.slots;return n;}
void constraints(const Input& x,const Candidate& c){
  check(inspect_candidate(x,c).status=="model_ready","P2 independently validates neighborhood/final constraints");
  check(c.machines.size()==x.machines.size(),"all physical machines retained");
  std::set<std::string> ids;
  for(const auto& mp:c.machines){const auto& m=*std::find_if(x.machines.begin(),x.machines.end(),[&](const auto& a){return a.id==mp.machine_id;});
    check(mp.fixed_roles==m.fixed_roles,"fixed control/data positions unchanged");
    double cpu=0;int64_t memory=0,cache=0;std::set<std::string> local;
    for(const auto& a:mp.allocations){cpu+=a.cpu_cores;memory+=a.memory_bytes;cache+=a.cache_bytes;
      check(ids.insert(a.node_id).second&&local.insert(a.role).second&&a.node_id.size()<=64,"unique role identities and one instance per role/host");
      check(a.cpu_cores>0&&a.cpu_cores<=a.slots&&a.slots>=1&&a.slots<=1024,"positive useful CPU and slot quotas");
      check(std::find(m.allowed_roles.begin(),m.allowed_roles.end(),a.role)!=m.allowed_roles.end(),"allowed execution roles only");
      if(a.role=="compile")check(a.cache_bytes==0,"no fictitious compiler object cache");
    }
    check(cpu<=m.cpu_cores.value()-m.reserved_cpu_cores.value()+1e-9,"shared physical CPU budget");
    check(memory<=m.memory_bytes.value()-m.reserved_memory_bytes.value(),"shared physical RAM budget");
    check(cache<=m.cache_bytes.value_or(0),"shared disk cache budget");
  }
}
void result_checks(const Input& x,const AnnealResult& r){
  check(r.status=="ready"&&r.evaluation&&r.greedy.evaluation,"initial and final results fully evaluated");
  constraints(x,r.candidate);
  check(r.evaluation->makespan_ms.value()<=r.greedy.evaluation->makespan_ms.value(),"retained best never worse than greedy baseline");
  auto independent=evaluate(x,r.candidate);near(independent.makespan_ms.value(),r.evaluation->makespan_ms.value(),"P3.1 independent final forecast");
  check(independent.download_bytes==r.evaluation->download_bytes,"download count independently reproduced");
  check(r.iterations<=r.options.iterations&&r.evaluations<=r.iterations,"proposal and evaluation budgets bounded");
  check(r.proposal_attempts<=16*r.iterations&&r.proposal_attempts==r.rejected_generation+r.evaluations,"all generation attempts accounted for");
  check(r.accepted<=r.evaluations&&r.accepted_worse<=r.accepted,"acceptance counters consistent");
  check(r.candidate.algorithm=="anneal"&&r.candidate.seed==r.options.seed&&r.candidate.iterations==static_cast<int64_t>(r.iterations),"actual seed and iterations in candidate metadata");
  double previous_best=r.greedy.evaluation->makespan_ms.value(),previous_temperature=std::numeric_limits<double>::infinity();
  for(const auto& s:r.steps){check(s.temperature_ms>0&&s.temperature_ms<=previous_temperature,"positive monotonic cooling schedule");
    check(s.best_ms<=previous_best,"best-so-far trajectory nonincreasing");check(s.generation_attempts>=1&&s.generation_attempts<=16,"each step has bounded generation");
    if(s.accepted)check(s.status=="evaluated"&&s.proposal_ms.has_value(),"only completely evaluated proposals accepted");previous_best=s.best_ms;previous_temperature=s.temperature_ms;}
}
}  // namespace

int main(int argc,char** argv)try{
  check(argc==2,"examples path required");std::filesystem::path base(argv[1]);Temp temp;
  check(anneal_accept(100,90,1,0.99),"improving move always accepted");check(anneal_accept(100,100,1,0.99),"ties can explore other configurations");
  check(anneal_accept(100,110,10,0.2),"Metropolis accepts uphill move below exp(-delta/T)");check(!anneal_accept(100,110,10,0.9),"Metropolis rejects uphill draw above threshold");
  check(!anneal_accept(100,110,0.1,0.1),"cooling suppresses uphill acceptance");
  rejected([]{anneal_accept(1,2,0,0.1);},"zero temperature invalid");rejected([]{anneal_accept(1,2,1,1);},"acceptance draw range checked");
  auto x=read_input((base/"role_input_evaluation.json").string());for(auto& q:x.problems){q.expected_submissions=2;q.test_case_count=2;}
  auto neighborhood=x;for(size_t h=2;h<neighborhood.machines.size();++h)neighborhood.machines[h].allowed_roles={"compile","eval","special"};
  auto extra=neighborhood.machines.back();extra.id="worker-c";neighborhood.machines.push_back(extra);
  auto manual=read_candidate((base/"role_candidate_evaluation.json").string());manual.machines.push_back({"worker-c",{},{}});manual.machines[2].allocations[0].cache_bytes=0;
  for(auto kind:{"add_role","remove_role","migrate_role","cpu_quota","slots_ram","cache_quota"}){
    bool found=false;
    for(uint32_t seed=0;seed<64&&!found;++seed){auto p=propose_role_neighbor(neighborhood,manual,kind,seed);if(!p.candidate)continue;found=true;constraints(neighborhood,*p.candidate);
      if(p.kind=="add_role")check(instances(*p.candidate)==instances(manual)+1,"role addition changes role set");
      if(p.kind=="remove_role")check(instances(*p.candidate)+1==instances(manual),"role removal preserves required coverage");
      if(p.kind=="migrate_role")check(instances(*p.candidate)==instances(manual),"atomic role migration preserves global instance count");
      if(p.kind=="slots_ram")check(slots(*p.candidate)!=slots(manual),"slot move changes concurrency with corresponding RAM");
    }
    check(found,"each required role/resource neighborhood has a valid independent proposal");
  }
  rejected([&]{propose_role_neighbor(neighborhood,manual,"task_assignment",7);},"no real task-placement neighborhood");
  auto o=options();auto r=solve_roles_anneal(x,o);result_checks(x,r);check(r.iterations==o.iterations&&r.steps.size()==o.iterations,"requested proposal budget actually exercised");
  auto again=solve_roles_anneal(x,o);check(anneal_plan_json(r)==anneal_plan_json(again),"fixed-seed output byte reproducible");
  check(anneal_report_json(r)==anneal_report_json(again),"fixed-seed trajectory and comparison byte reproducible");
  o.trace=false;auto no_trace=solve_roles_anneal(x,o);check(no_trace.steps.empty()&&no_trace.search_sha256==r.search_sha256&&anneal_plan_json(no_trace)==anneal_plan_json(r),"trace capture does not alter search or result");
  o=options();o.seed=42;auto another=solve_roles_anneal(x,o);result_checks(x,another);
  check(another.search_sha256!=r.search_sha256,"different seeds exercise different proposal trajectories");
  check(r.accepted_worse+another.accepted_worse>0,"actual searches exercise uphill exploration");
  auto path=temp.dir/"deployment_plan.json";{std::ofstream f(path);f<<anneal_plan_json(r);}
  auto parsed=read_candidate(path.string());constraints(x,parsed);near(evaluate(x,parsed).makespan_ms.value(),r.evaluation->makespan_ms.value(),"serialized v2 annealing plan independently re-evaluated");
  auto json=Json::parse(anneal_plan_json(r));json_object* found=nullptr;check(!json_object_object_get_ex(json.get(),"assignments",&found),"deployment plan contains no task-location table");
  o=options();o.iterations=0;auto zero=solve_roles_anneal(x,o);result_checks(x,zero);
  check(zero.iterations==0&&zero.evaluations==0&&zero.stop_reason=="zero_iterations","zero iteration budget returns explicit greedy baseline");
  check(zero.evaluation->configuration_sha256==zero.greedy.evaluation->configuration_sha256,"zero iterations leaves baseline resources unchanged");
  auto idle=x;for(auto& q:idle.problems){q.expected_submissions=0;q.artifacts.reset();}auto empty=solve_roles_anneal(idle,options());result_checks(idle,empty);
  check(empty.iterations==0&&empty.stop_reason=="zero_demand"&&empty.evaluation->makespan_ms==Measure(0),"zero demand skips fictitious annealing");
  auto partial=read_input((base/"role_input_partial.json").string());auto missing=solve_roles_anneal(partial,options());
  check(missing.status=="needs_information"&&!missing.evaluation&&missing.evaluations==0,"missing input blocks annealing without fabricated predictions");
  auto uncertain=x;for(auto& q:uncertain.problems)q.expected_submissions.reset();for(auto& m:uncertain.machines)m.allowed_roles.clear();
  check(solve_roles_anneal(uncertain,options()).status=="needs_information","unknown demand still does not prove infeasibility");
  auto impossible=x;for(auto& m:impossible.machines)m.allowed_roles.clear();auto failed=solve_roles_anneal(impossible,options());
  check(failed.status=="infeasible"&&!failed.evaluation&&failed.iterations==0,"no valid greedy seed keeps explicit infeasibility");
  o=options();o.greedy.evaluator.max_operations=1;auto limited=solve_roles_anneal(x,o);
  check(limited.status=="model_limit"&&!limited.evaluation&&limited.evaluations==0,"evaluation model cap respected before annealing");
  o=options();o.greedy.construction_steps=1;check(solve_roles_anneal(x,o).status=="search_limit","cover search cap never mislabeled infeasible");
  o=options();o.iterations=5001;rejected([&]{solve_roles_anneal(x,o);},"proposal budget cap enforced");
  o=options();o.temperature_fraction=0;rejected([&]{solve_roles_anneal(x,o);},"temperature parameters validated");
  o=options();o.cooling_ratio=std::numeric_limits<double>::quiet_NaN();rejected([&]{solve_roles_anneal(x,o);},"non-finite cooling rejected");
  std::cout<<"P3.3 role-anneal checks passed: "<<checks<<"\n";return 0;
}catch(const std::exception& e){std::cerr<<"P3.3 role-anneal failure: "<<e.what()<<'\n';return 1;}
