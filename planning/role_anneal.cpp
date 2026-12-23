#include "role_anneal.hpp"
#include "algoos/protocol/json.hpp"
#include "algoos/protocol/digest.hpp"

#include <algorithm>
#include <array>
#include <cmath>
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <limits>
#include <locale>
#include <random>
#include <set>
#include <sstream>
#include <tuple>

namespace algoos::planning::roles {
namespace {
using algoos::protocol::Json;
const std::array<std::string,3> ROLES{"compile","eval","special"};
const std::array<std::string,6> MOVES{"add_role","remove_role","migrate_role","cpu_quota","slots_ram","cache_quota"};
constexpr size_t MAX_GENERATION_ATTEMPTS=16;
void require(bool ok,const std::string& why){if(!ok)throw InputError(why);}
bool contains(const std::vector<std::string>& a,const std::string& b){return std::find(a.begin(),a.end(),b)!=a.end();}
int role_number(const std::string& r){auto it=std::find(ROLES.begin(),ROLES.end(),r);require(it!=ROLES.end(),"unsupported execution role");return static_cast<int>(it-ROLES.begin());}
bool better(const Evaluation& a,const Evaluation& b){return std::tuple{a.makespan_ms.value(),a.download_bytes,a.configuration_sha256}<std::tuple{b.makespan_ms.value(),b.download_bytes,b.configuration_sha256};}

// mt19937_64 has a specified integer stream. Avoid implementation-dependent
// standard distributions for index and acceptance draws.
struct Random {
  std::mt19937_64& engine;
  size_t index(size_t n){require(n>0,"empty random choice");uint64_t bound=n,threshold=(uint64_t(0)-bound)%bound;
    uint64_t x;do{x=engine();}while(x<threshold);return static_cast<size_t>(x%bound);}
  double unit(){return static_cast<double>(engine()>>11)*0x1.0p-53;}
};
std::string resource_key(const Candidate& c){
  std::ostringstream out;out.imbue(std::locale::classic());out<<std::setprecision(17);
  for(const auto& m:c.machines){out<<m.machine_id<<':';for(const auto& a:m.allocations){out<<a.role<<','<<a.cpu_cores<<','<<a.memory_bytes<<','<<a.slots<<','<<a.cache_bytes<<';';}out<<'|';}return out.str();
}
struct Host {Machine machine;double cpu;int64_t memory,cache;};
struct Location {size_t host,instance;};

class Space {
 public:
  Space(const Input& input,const Inspection& inspection):input_(input){
    require(inspection.status=="model_ready","role neighborhood requires complete input information");
    auto machines=input.machines;std::sort(machines.begin(),machines.end(),[](const auto& a,const auto& b){return a.id<b.id;});
    for(const auto& m:machines){const auto& r=*std::find_if(inspection.resources.begin(),inspection.resources.end(),[&](const auto& x){return x.machine_id==m.id;});
      hosts_.push_back({m,r.available_cpu_cores.value(),r.available_memory_bytes.value(),r.effective_cache_bytes.value()});}
    for(int r=0;r<3;++r){peak_[r]=inspection.demands[r].peak_memory_per_slot.value();operations_[r]=inspection.demands[r].operations.value();}
  }

  RoleProposal propose(const Candidate& current,const std::string& kind,Random& random)const{
    require(std::find(MOVES.begin(),MOVES.end(),kind)!=MOVES.end(),"unknown role-neighborhood kind");
    auto next=current;canonical(next);auto before=resource_key(next);std::string detail,reason;
    bool changed=false;
    if(kind=="add_role")changed=add(next,random,detail,reason);
    else if(kind=="remove_role")changed=remove(next,random,detail,reason);
    else if(kind=="migrate_role")changed=migrate(next,random,detail,reason);
    else if(kind=="cpu_quota")changed=cpu(next,random,detail,reason);
    else if(kind=="slots_ram")changed=slots(next,random,detail,reason);
    else changed=cache(next,random,detail,reason);
    if(!changed)return {kind,detail,reason,{}};
    canonical(next);if(resource_key(next)==before)return {kind,detail,"no_resource_change",{}};
    auto checked=inspect_candidate(input_,next);
    if(checked.status!="model_ready")return {kind,detail,"resource_constraints",{}};
    return {kind,detail,"",std::move(next)};
  }
 private:
  void canonical(Candidate& c)const{
    require(c.machines.size()==hosts_.size(),"candidate must retain every physical machine");
    std::sort(c.machines.begin(),c.machines.end(),[](const auto& a,const auto& b){return a.machine_id<b.machine_id;});
    for(size_t h=0;h<hosts_.size();++h){auto& m=c.machines[h];require(m.machine_id==hosts_[h].machine.id,"candidate machine mismatch");
      std::sort(m.allocations.begin(),m.allocations.end(),[](const auto& a,const auto& b){return a.role<b.role;});
      std::set<std::string> seen;
      for(auto& a:m.allocations){int r=role_number(a.role);require(operations_[r]>0,"neighborhood excludes zero-demand roles");require(seen.insert(a.role).second,"one instance per role per machine required");a.node_id=a.role+"-m"+std::to_string(h+1);}
    }
    c.status="draft";c.has_estimated_metrics=false;c.example_only=false;
  }
  std::vector<Location> locations(const Candidate& c,bool cached_only=false)const{
    std::vector<Location> out;
    for(size_t h=0;h<c.machines.size();++h)for(size_t a=0;a<c.machines[h].allocations.size();++a){
      if(!cached_only||c.machines[h].allocations[a].role!="compile")out.push_back({h,a});
    }
    return out;
  }
  bool present(const MachinePlan& m,int r)const{return std::any_of(m.allocations.begin(),m.allocations.end(),[&](const auto& a){return a.role==ROLES[r];});}
  double used_cpu(const MachinePlan& m)const{double x=0;for(const auto& a:m.allocations)x+=a.cpu_cores;return x;}
  int64_t used_ram(const MachinePlan& m)const{int64_t x=0;for(const auto& a:m.allocations)x+=a.memory_bytes;return x;}
  int64_t used_cache(const MachinePlan& m)const{int64_t x=0;for(const auto& a:m.allocations)x+=a.cache_bytes;return x;}
  std::string label(size_t h,const Allocation& a)const{return hosts_[h].machine.id+":"+a.role;}
  double minimum_cpu(size_t h,size_t count)const{return std::min(0.125,hosts_[h].cpu/(16.0*static_cast<double>(std::max<size_t>(1,count))));}
  bool minimal_machine(Candidate& c,size_t h,std::string& reason)const{
    auto& m=c.machines[h];if(hosts_[h].cpu<=0){reason="no_cpu";return false;}
    int64_t free=hosts_[h].memory;
    for(const auto& a:m.allocations){int r=role_number(a.role);if(peak_[r]>free){reason="minimal_role_RAM_does_not_fit";return false;}free-=peak_[r];}
    double cores=std::min(1.0,hosts_[h].cpu/static_cast<double>(m.allocations.size()));
    for(auto& a:m.allocations){a.cpu_cores=cores;a.slots=1;a.memory_bytes=peak_[role_number(a.role)];}
    return true;
  }
  bool add(Candidate& c,Random& random,std::string& detail,std::string& reason)const{
    std::vector<std::pair<size_t,int>> choices;
    for(size_t h=0;h<hosts_.size();++h)for(int r=0;r<3;++r)if(operations_[r]>0&&contains(hosts_[h].machine.allowed_roles,ROLES[r])&&!present(c.machines[h],r))choices.emplace_back(h,r);
    if(choices.empty()){reason="no_allowed_new_role";return false;}
    auto [h,r]=choices[random.index(choices.size())];detail=hosts_[h].machine.id+" add "+ROLES[r];
    c.machines[h].allocations.push_back({ROLES[r],"",1,peak_[r],1,0});return minimal_machine(c,h,reason);
  }
  bool remove(Candidate& c,Random& random,std::string& detail,std::string& reason)const{
    std::array<size_t,3> count{};for(const auto& l:locations(c))++count[role_number(c.machines[l.host].allocations[l.instance].role)];
    auto choices=locations(c);std::erase_if(choices,[&](const auto& l){return count[role_number(c.machines[l.host].allocations[l.instance].role)]<=1;});
    if(choices.empty()){reason="all_roles_are_last_replicas";return false;}
    auto l=choices[random.index(choices.size())];detail=label(l.host,c.machines[l.host].allocations[l.instance])+" remove";
    c.machines[l.host].allocations.erase(c.machines[l.host].allocations.begin()+static_cast<ptrdiff_t>(l.instance));return true;
  }
  bool migrate(Candidate& c,Random& random,std::string& detail,std::string& reason)const{
    auto all=locations(c);if(all.empty()){reason="no_execution_instances";return false;}
    auto l=all[random.index(all.size())];auto a=c.machines[l.host].allocations[l.instance];int r=role_number(a.role);std::vector<size_t> destinations;
    for(size_t h=0;h<hosts_.size();++h)if(h!=l.host&&contains(hosts_[h].machine.allowed_roles,a.role)&&!present(c.machines[h],r))destinations.push_back(h);
    if(destinations.empty()){reason="no_migration_target";return false;}
    auto h=destinations[random.index(destinations.size())];detail=label(l.host,a)+" -> "+hosts_[h].machine.id;
    c.machines[l.host].allocations.erase(c.machines[l.host].allocations.begin()+static_cast<ptrdiff_t>(l.instance));
    a.cache_bytes=0;c.machines[h].allocations.push_back(a);return minimal_machine(c,h,reason);
  }
  bool cpu(Candidate& c,Random& random,std::string& detail,std::string& reason)const{
    auto all=locations(c);if(all.empty()){reason="no_execution_instances";return false;}
    auto l=all[random.index(all.size())];auto& m=c.machines[l.host];auto& a=m.allocations[l.instance];detail=label(l.host,a);
    double floor=minimum_cpu(l.host,m.allocations.size()),step=std::min(0.5,hosts_[l.host].cpu/8.0);
    if(random.index(2)==0){if(a.cpu_cores<=floor){reason="CPU_floor";return false;}a.cpu_cores=std::max(floor,a.cpu_cores-step);detail+=" CPU down";return true;}
    double room=static_cast<double>(a.slots)-a.cpu_cores;
    if(room<=0){reason="CPU_at_slot_cap";return false;}
    double free=std::max(0.0,hosts_[l.host].cpu-used_cpu(m)),delta=std::min({step,room,free});
    if(delta>0){a.cpu_cores+=delta;detail+=" CPU from idle";return true;}
    std::vector<size_t> donors;for(size_t i=0;i<m.allocations.size();++i)if(i!=l.instance&&m.allocations[i].cpu_cores>floor)donors.push_back(i);
    if(donors.empty()){reason="no_CPU_donor";return false;}
    auto& donor=m.allocations[donors[random.index(donors.size())]];delta=std::min({step,room,donor.cpu_cores-floor});
    donor.cpu_cores-=delta;a.cpu_cores+=delta;detail+=" CPU from "+donor.role;return true;
  }
  bool slots(Candidate& c,Random& random,std::string& detail,std::string& reason)const{
    auto all=locations(c);if(all.empty()){reason="no_execution_instances";return false;}
    auto l=all[random.index(all.size())];auto& m=c.machines[l.host];auto& a=m.allocations[l.instance];int r=role_number(a.role);detail=label(l.host,a);
    if(random.index(2)==0){
      if(a.slots<=1){reason="one_slot_minimum";return false;}
      --a.slots;a.memory_bytes=peak_[r]*a.slots;a.cpu_cores=std::min(a.cpu_cores,static_cast<double>(a.slots));detail+=" slots/RAM down";return true;
    }
    if(a.slots>=std::min<int64_t>(1024,operations_[r])||peak_[r]>hosts_[l.host].memory-used_ram(m)){reason="slot_RAM_or_count_cap";return false;}
    ++a.slots;a.memory_bytes+=peak_[r];detail+=" slots/RAM up";return true;
  }
  bool cache(Candidate& c,Random& random,std::string& detail,std::string& reason)const{
    auto all=locations(c,true);if(all.empty()){reason="no_cached_role";return false;}
    auto l=all[random.index(all.size())];auto& m=c.machines[l.host];auto& a=m.allocations[l.instance];int64_t cap=hosts_[l.host].cache;
    if(cap<=0){reason="no_disk_cache_capacity";return false;}
    int64_t step=std::max<int64_t>(1,cap/8);detail=label(l.host,a);
    if(random.index(2)==0){a.cache_bytes-=std::min(a.cache_bytes,step);detail+=" cache down";return true;}
    auto free=cap-used_cache(m);if(free>0){a.cache_bytes+=std::min(free,step);detail+=" cache from idle";return true;}
    std::vector<size_t> donors;for(size_t i=0;i<m.allocations.size();++i)if(i!=l.instance&&m.allocations[i].role!="compile"&&m.allocations[i].cache_bytes>0)donors.push_back(i);
    if(donors.empty()){reason="no_cache_donor";return false;}
    auto& donor=m.allocations[donors[random.index(donors.size())]];auto delta=std::min(step,donor.cache_bytes);donor.cache_bytes-=delta;a.cache_bytes+=delta;detail+=" cache from "+donor.role;return true;
  }
  const Input& input_;std::vector<Host> hosts_;std::array<int64_t,3> peak_{},operations_{};
};

Json metrics(const Evaluation& e){auto j=Json::object();j.add("estimated_makespan_ms",json_object_new_double(e.makespan_ms.value()));j.add_int("estimated_download_bytes",e.download_bytes);j.add_int("estimated_upload_bytes",e.upload_bytes);return j;}
Json step_json(const AnnealStep& s){auto j=Json::object();j.add_int("step",s.step);j.add_int("generation_attempts",s.generation_attempts);j.add_string("move",s.kind);j.add_string("detail",s.detail);j.add_string("status",s.status);j.add_string("configuration_sha256",s.configuration_sha256);
  j.add("temperature_ms",json_object_new_double(s.temperature_ms));j.add("current_makespan_ms",json_object_new_double(s.current_ms));j.add("best_makespan_ms",json_object_new_double(s.best_ms));
  if(s.proposal_ms)j.add("proposal_makespan_ms",json_object_new_double(*s.proposal_ms));else j.add_null("proposal_makespan_ms");
  if(s.acceptance_draw)j.add("acceptance_draw",json_object_new_double(*s.acceptance_draw));else j.add_null("acceptance_draw");
  j.add_bool("accepted",s.accepted);j.add_bool("improved_best",s.improved_best);return j;
}
}  // namespace

RoleProposal propose_role_neighbor(const Input& input,const Candidate& current,const std::string& kind,uint32_t seed){
  auto inspection=inspect_evaluation_input(input);require(inspection.status=="model_ready","role neighborhood requires complete input");
  require(inspect_candidate(input,current).status=="model_ready","invalid starting role candidate");
  std::mt19937_64 engine(seed);Random random{engine};return Space(input,inspection).propose(current,kind,random);
}
bool anneal_accept(double current,double proposal,double temperature,double draw){
  require(std::isfinite(current)&&current>=0&&std::isfinite(proposal)&&proposal>=0&&std::isfinite(temperature)&&temperature>0&&std::isfinite(draw)&&draw>=0&&draw<1,"invalid Metropolis input");
  return proposal<=current||draw<std::exp((current-proposal)/temperature);
}

AnnealResult solve_roles_anneal(const Input& input,AnnealOptions options){
  require(options.iterations<=5000,"annealing iterations must be 0..5000");
  require(std::isfinite(options.temperature_fraction)&&options.temperature_fraction>0&&options.temperature_fraction<=1,"temperature fraction must be in (0,1]");
  require(std::isfinite(options.cooling_ratio)&&options.cooling_ratio>0&&options.cooling_ratio<=1,"cooling ratio must be in (0,1]");
  options.greedy.evaluator.trace=false;
  AnnealResult out;out.options=options;out.greedy=solve_roles_greedy(input,options.greedy);out.candidate=out.greedy.candidate;out.status=out.greedy.status;
  out.candidate.algorithm="anneal";out.candidate.variant="role_sa";out.candidate.seed=options.seed;out.candidate.iterations=0;
  if(!out.greedy.evaluation){out.stop_reason="baseline_"+out.status;return out;}
  out.evaluation=out.greedy.evaluation;out.status="ready";auto current=out.candidate;auto current_evaluation=out.evaluation.value();
  out.initial_temperature_ms=std::max(1.0,current_evaluation.makespan_ms.value()*options.temperature_fraction);
  out.search_sha256=algoos::protocol::hash_field("role-sa-v1:"+current_evaluation.configuration_sha256);
  std::set<std::string> visited{current_evaluation.configuration_sha256};
  bool active=std::any_of(out.greedy.inspection.demands.begin(),out.greedy.inspection.demands.end(),[](const auto& d){return d.operations.value()>0;});
  if(!active)out.stop_reason="zero_demand";
  else if(!options.iterations)out.stop_reason="zero_iterations";
  else{
    Space space(input,out.greedy.inspection);std::mt19937_64 engine(options.seed);Random random{engine};
    for(size_t i=0;i<options.iterations;++i){
      double fraction=static_cast<double>(i)/static_cast<double>(std::max<size_t>(1,options.iterations-1));
      AnnealStep step{};step.step=i+1;step.temperature_ms=out.initial_temperature_ms*std::pow(options.cooling_ratio,fraction);
      step.current_ms=current_evaluation.makespan_ms.value();step.best_ms=out.evaluation->makespan_ms.value();
      RoleProposal proposal;std::string generation_log;
      for(size_t attempt=0;attempt<MAX_GENERATION_ATTEMPTS;++attempt){
        ++out.proposal_attempts;++step.generation_attempts;
        proposal=space.propose(current,MOVES[random.index(MOVES.size())],random);
        generation_log+=proposal.kind+":"+proposal.reason+";";
        if(proposal.candidate)break;
        ++out.rejected_generation;
      }
      step.kind=proposal.kind;step.detail=proposal.detail;
      if(!proposal.candidate)step.status="no_valid_proposal:"+proposal.reason;
      else{
        ++out.evaluations;
        try{
          auto e=evaluate(input,*proposal.candidate,options.greedy.evaluator);step.status=e.status;step.configuration_sha256=e.configuration_sha256;
          if(e.status=="evaluated"){
            step.proposal_ms=e.makespan_ms;visited.insert(e.configuration_sha256);
            if(e.makespan_ms.value()>current_evaluation.makespan_ms.value())step.acceptance_draw=random.unit();
            step.accepted=anneal_accept(current_evaluation.makespan_ms.value(),e.makespan_ms.value(),step.temperature_ms,step.acceptance_draw.value_or(0.0));
            if(step.accepted){++out.accepted;if(e.makespan_ms.value()>current_evaluation.makespan_ms.value())++out.accepted_worse;
              current=std::move(*proposal.candidate);current_evaluation=std::move(e);
              if(better(current_evaluation,*out.evaluation)){out.evaluation=current_evaluation;out.candidate=current;step.improved_best=true;}}
          }else ++out.model_rejections;
        }catch(const InputError& error){++out.model_rejections;step.status="evaluation_error";step.detail+="; "+std::string(error.what());}
      }
      ++out.iterations;step.current_ms=current_evaluation.makespan_ms.value();step.best_ms=out.evaluation->makespan_ms.value();
      out.search_sha256=algoos::protocol::hash_field(out.search_sha256+generation_log+step_json(step).dump());
      if(options.trace)out.steps.push_back(std::move(step));
    }
    out.stop_reason="iteration_budget_reached";
  }
  out.unique_configurations=visited.size();out.candidate.algorithm="anneal";out.candidate.variant="role_sa";out.candidate.seed=options.seed;out.candidate.iterations=static_cast<int64_t>(out.iterations);out.candidate.status="ready";out.candidate.has_estimated_metrics=true;
  return out;
}

std::string anneal_plan_json(const AnnealResult& r){
  auto adapter=r.greedy;adapter.candidate=r.candidate;adapter.evaluation=r.evaluation;adapter.evaluations=r.iterations;
  auto j=Json::parse(greedy_plan_json(adapter));j.add_string("algorithm","anneal");j.add_string("variant","role_sa");j.add_int("seed",r.options.seed);j.add_int("iterations",r.iterations);
  auto assumptions=json_object_object_get(j.get(),"assumptions");auto a=Json::object();a.add_string("path","/machines");a.add_string("basis","P3.3 bounded simulated annealing from the recorded greedy baseline; final best retained including the initial candidate");
  auto settings=Json::object();settings.add_int("seed",r.options.seed);settings.add_int("requested_iterations",r.options.iterations);settings.add_int("actual_iterations",r.iterations);settings.add_int("anneal_evaluations",r.evaluations);settings.add_int("greedy_evaluations",r.greedy.evaluations);
  settings.add("temperature_fraction",json_object_new_double(r.options.temperature_fraction));settings.add("initial_temperature_ms",json_object_new_double(r.initial_temperature_ms));settings.add("cooling_ratio",json_object_new_double(r.options.cooling_ratio));settings.add_int("generation_attempts_per_iteration",MAX_GENERATION_ATTEMPTS);
  settings.add_string("neighborhood","role add/remove/migrate; CPU quota; slots with peak RAM; disk-cache quota");settings.add_string("CPU_floor","min(0.125, machine_available_CPU/(16*local_role_count))");a.add("value",std::move(settings));json_object_array_add(assumptions,a.release());
  auto diagnostics=Json::array();for(const auto& d:r.candidate.diagnostics)json_object_array_add(diagnostics.get(),json_object_new_string(d.c_str()));
  std::string summary="search_status="+r.status+"; stop="+r.stop_reason+"; offline role plan; activation requires validated runtime packages and control roster";json_object_array_add(diagnostics.get(),json_object_new_string(summary.c_str()));j.add("diagnostics",std::move(diagnostics));return j.dump();
}
std::string anneal_report_json(const AnnealResult& r){
  auto j=Json::object();j.add_string("kind","role_anneal_comparison");j.add_int("version",2);j.add_string("status",r.status);j.add_string("input_sha256",r.candidate.input_sha256);j.add_bool("deployment_executed",false);j.add_string("objective","estimated_makespan_ms");
  j.add_int("seed",r.options.seed);j.add_int("requested_iterations",r.options.iterations);j.add_int("actual_iterations",r.iterations);j.add_int("greedy_evaluations",r.greedy.evaluations);j.add_int("anneal_evaluations",r.evaluations);j.add_int("total_evaluations",r.greedy.evaluations+r.evaluations);
  j.add_int("proposal_attempts",r.proposal_attempts);j.add_int("rejected_generation",r.rejected_generation);j.add_int("accepted",r.accepted);j.add_int("accepted_worse",r.accepted_worse);j.add_int("model_rejections",r.model_rejections);j.add_int("unique_evaluated_configurations",r.unique_configurations);
  j.add_string("stop_reason",r.stop_reason);j.add_string("search_sha256",r.search_sha256);j.add("initial_temperature_ms",json_object_new_double(r.initial_temperature_ms));
  if(r.greedy.evaluation){j.add("greedy_metrics",metrics(*r.greedy.evaluation));j.add_string("greedy_configuration_sha256",r.greedy.evaluation->configuration_sha256);}else{j.add_null("greedy_metrics");j.add_null("greedy_configuration_sha256");}
  if(r.evaluation){j.add("anneal_metrics",metrics(*r.evaluation));j.add_string("configuration_sha256",r.evaluation->configuration_sha256);}else{j.add_null("anneal_metrics");j.add_null("configuration_sha256");}
  j.add("greedy_baseline",Json::parse(greedy_report_json(r.greedy)));j.add("plan",Json::parse(anneal_plan_json(r)));
  if(r.options.trace){auto steps=Json::array();for(const auto& s:r.steps)json_object_array_add(steps.get(),step_json(s).release());j.add("steps",std::move(steps));}
  return j.dump();
}

int roles_anneal_cli(int argc,char** argv){
  try{
    std::string input,report;AnnealOptions options;std::set<std::string> seen;
    for(int i=2;i<argc;++i){std::string key=argv[i];require(seen.insert(key).second,"duplicate option");if(key=="--trace"){options.trace=true;continue;}
      require(key=="--input"||key=="--report"||key=="--seed"||key=="--iterations"||key=="--greedy-budget"||key=="--greedy-variant","unsupported roles-anneal option");require(i+1<argc,"missing option value");std::string value=argv[++i];
      if(key=="--input")input=value;else if(key=="--report")report=value;else if(key=="--greedy-variant")options.greedy.variant=value;
      else{require(!value.empty()&&value.size()<=10&&value.find_first_not_of("0123456789")==std::string::npos,"expected nonnegative integer");auto n=std::stoull(value);
        if(key=="--seed"){require(n<=4294967295ULL,"seed outside uint32 range");options.seed=static_cast<uint32_t>(n);}else if(key=="--iterations"){require(n<=5000,"iterations must be 0..5000");options.iterations=static_cast<size_t>(n);}else{require(n>=1&&n<=512,"greedy budget must be 1..512");options.greedy.evaluations_per_variant=static_cast<size_t>(n);}}}
    require(!input.empty(),"usage: algoos-plan roles-anneal --input v2.json [--seed 7] [--iterations 200] [--greedy-budget 32] [--greedy-variant best] [--report comparison.json] [--trace]");
    require(!options.trace||!report.empty(),"--trace requires --report");
    if(!report.empty())require(std::filesystem::weakly_canonical(report)!=std::filesystem::weakly_canonical(input)&&(!std::filesystem::exists(report)||!std::filesystem::equivalent(report,input)),"report must not overwrite input");
    auto result=solve_roles_anneal(read_input(input),options);
    if(!report.empty()){std::ofstream file(report,std::ios::binary);require(file.good(),"cannot open annealing report");file<<anneal_report_json(result)<<'\n';file.close();require(!file.fail(),"annealing report write failed");}
    std::cout<<anneal_plan_json(result)<<'\n';return result.status=="ready"?0:result.status=="needs_information"?2:1;
  }catch(const std::exception& e){auto j=Json::object();j.add_string("kind","role_planning_error");j.add_int("version",2);j.add_string("status","invalid_input");j.add_string("error",e.what());std::cout<<j.dump()<<'\n';return 1;}
}
}  // namespace algoos::planning::roles
