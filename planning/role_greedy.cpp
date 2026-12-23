#include "role_greedy.hpp"
#include "algoos/protocol/json.hpp"

#include <algorithm>
#include <array>
#include <bit>
#include <cmath>
#include <fstream>
#include <filesystem>
#include <functional>
#include <iomanip>
#include <iostream>
#include <limits>
#include <numeric>
#include <set>
#include <sstream>
#include <tuple>

namespace algoos::planning::roles {
namespace {
using algoos::protocol::Json;
using Real = long double;
const std::array<std::string,3> NAMES{"compile","eval","special"};
const std::vector<std::string> VARIANTS{"balanced","compute_first","network_first"};
void require(bool ok, const std::string& why) { if (!ok) throw InputError(why); }
bool has(const std::vector<std::string>& v, const std::string& x) { return std::find(v.begin(),v.end(),x)!=v.end(); }
bool better(const Evaluation& a, const Evaluation& b) {
  return std::tuple{a.makespan_ms.value(),a.download_bytes,a.configuration_sha256} <
    std::tuple{b.makespan_ms.value(),b.download_bytes,b.configuration_sha256};
}
Candidate base_candidate(const Input& input) {
  Candidate c; c.algorithm="greedy";c.variant="best";c.status="draft";c.runtime_policy=input.runtime_policy;c.input_sha256=input.input_sha256;
  for (const auto& m:input.machines) c.machines.push_back({m.id,m.fixed_roles,{}});
  std::sort(c.machines.begin(),c.machines.end(),[](const auto& a,const auto& b){return a.machine_id<b.machine_id;});
  return c;
}
int mask(const MachinePlan& m) {
  int out=0;for(const auto& a:m.allocations) for(int r=0;r<3;++r) if(a.role==NAMES[r]) out|=1<<r;return out;
}
std::string signature(const Candidate& c) {
  std::ostringstream out;out<<std::setprecision(17);
  for(const auto& m:c.machines){
    out<<m.machine_id<<':';
    for(const auto& a:m.allocations){out<<a.role<<','<<a.cpu_cores<<','<<a.memory_bytes<<','<<a.slots<<','<<a.cache_bytes<<';';}
    out<<'|';
  }
  return out.str();
}
struct Host { Machine m; double cpu;int64_t memory,cache; };
class Builder {
 public:
  Builder(const Input& input,const Inspection& check,const GreedyOptions& options,std::string variant)
    :input_(input),options_(options),variant_(std::move(variant)) {
    auto sorted=input.machines;std::sort(sorted.begin(),sorted.end(),[](const auto& a,const auto& b){return a.id<b.id;});
    for(const auto& m:sorted){auto it=std::find_if(check.resources.begin(),check.resources.end(),[&](const auto& x){return x.machine_id==m.id;});
      hosts_.push_back({m,it->available_cpu_cores.value(),it->available_memory_bytes.value(),it->effective_cache_bytes.value()});
      if(has(m.fixed_roles,"data"))data_id_=m.id;
    }
    for(int r=0;r<3;++r){const auto& d=check.demands[r];work_[r]=d.reference_cpu_work_ms.value();peak_[r]=d.peak_memory_per_slot.value();ops_[r]=d.operations.value();if(ops_[r]>0)required_|=1<<r;}
    for(const auto& q:input.problems){auto n=q.expected_submissions.value();if(!n)continue;
      Real tests=Real(n)*q.test_case_count.value();const auto& a=q.artifacts.value();
      traffic_[0]+=Real(n)*(Real(a.source_bytes.value())+a.binary_bytes.value());
      traffic_[1]+=tests*(Real(a.binary_bytes.value())+q.input_bytes_per_case.value()+a.answer_bytes_per_case.value()+(q.judge_mode=="special"?q.output_bytes_per_case.value():0));
      working_set_[1]+=Real(n)*a.binary_bytes.value()+Real(q.test_case_count.value())*(Real(q.input_bytes_per_case.value())+a.answer_bytes_per_case.value());
      if(q.judge_mode=="special"){
        traffic_[2]+=tests*(Real(q.input_bytes_per_case.value())+q.output_bytes_per_case.value()+a.answer_bytes_per_case.value()+a.checker_bytes.value());
        working_set_[2]+=a.checker_bytes.value()+Real(q.test_case_count.value())*(Real(q.input_bytes_per_case.value())+a.answer_bytes_per_case.value()+Real(n)*q.output_bytes_per_case.value());
      }
    }
  }

  GreedyVariant run() {
    GreedyVariant result;result.variant=variant_;result.candidate=base_candidate(input_);result.candidate.variant=variant_;
    std::vector<int> roles;
    for(int r=0;r<3;++r)if(required_&(1<<r))roles.push_back(r);
    std::sort(roles.begin(),roles.end(),[&](int a,int b){
      auto scarcity=[&](int r){return std::count_if(hosts_.begin(),hosts_.end(),[&](const auto& h){return allowed(h,r);});};
      if(variant_=="balanced" && scarcity(a)!=scarcity(b))return scarcity(a)<scarcity(b);
      Real wa=variant_=="network_first"?traffic_[a]:work_[a],wb=variant_=="network_first"?traffic_[b]:work_[b];
      if(wa!=wb)return wa>wb;
      return a<b;
    });
    std::vector<int> sets(hosts_.size(),0);
    if(!seed(roles,0,sets,result.construction_steps)){
      result.status=construction_limited_?"search_limit":"infeasible";
      result.stop_reason=construction_limited_?"construction step budget reached; feasibility not disproved":"exhaustive minimal one-slot role cover cannot fit allowed hosts and RAM";
      return result;
    }
    for(size_t h=0;h<hosts_.size();++h)result.candidate.machines[h]=build_host(h,sets[h]).value();
    auto initial=evaluate(input_,result.candidate,options_.evaluator);++result.evaluations;
    result.trials.push_back({"initial",initial.status,initial.configuration_sha256,initial.makespan_ms});
    if(initial.status!="evaluated"){result.status=initial.status=="infeasible"?"candidate_rejected":initial.status;result.stop_reason="initial candidate could not be fully evaluated";return result;}
    result.initial=initial;result.best=std::move(initial);result.status="ready";
    std::set<std::string> seen{signature(result.candidate)};
    for(size_t round=0;round<options_.refinement_rounds;++round){
      if(result.evaluations>=options_.evaluations_per_variant){result.stop_reason="evaluation budget reached";break;}
      struct Move{size_t host;int roles;Real score;MachinePlan plan;};std::vector<Move> moves;
      std::array<int,3> coverage{};for(const auto& m:result.candidate.machines)for(int r=0;r<3;++r)if(mask(m)&(1<<r))++coverage[r];
      for(size_t h=0;h<hosts_.size();++h)for(int r:roles){
        int old=mask(result.candidate.machines[h]);bool removing=old&(1<<r);if(removing&&coverage[r]<=1)continue;
        int next=old^(1<<r);auto plan=build_host(h,next);if(!plan)continue;
        moves.push_back({h,next,proxy(result.candidate,h,*plan),std::move(*plan)});
      }
      std::sort(moves.begin(),moves.end(),[](const auto& a,const auto& b){return std::tie(a.score,a.host,a.roles)<std::tie(b.score,b.host,b.roles);});
      auto best=result.best.value();auto chosen=result.candidate;bool improved=false;bool limit=false;
      ++result.refinement_rounds;
      for(const auto& move:moves){
        auto next=result.candidate;next.machines[move.host]=move.plan;
        if(!seen.insert(signature(next)).second)continue;
        if(result.evaluations>=options_.evaluations_per_variant){limit=true;break;}
        auto e=evaluate(input_,next,options_.evaluator);++result.evaluations;
        result.trials.push_back({hosts_[move.host].m.id+" roles="+std::to_string(move.roles),e.status,e.configuration_sha256,e.makespan_ms});
        if(e.status=="evaluated"&&better(e,best)){best=std::move(e);chosen=std::move(next);improved=true;}
      }
      if(improved){result.best=std::move(best);result.candidate=std::move(chosen);}
      if(limit){result.stop_reason="evaluation budget reached";break;}
      if(!improved){result.stop_reason="no improving evaluated add/remove move";break;}
    }
    if(result.stop_reason.empty())result.stop_reason="refinement round budget reached";
    return result;
  }
 private:
  bool allowed(const Host& h,int r)const{return h.cpu>0&&h.memory>=peak_[r]&&has(h.m.allowed_roles,NAMES[r]);}
  bool minimal_fit(size_t h,int roles)const{
    int64_t free=hosts_[h].memory;
    for(int r=0;r<3;++r)if(roles&(1<<r)){if(!allowed(hosts_[h],r)||peak_[r]>free)return false;free-=peak_[r];}
    return true;
  }
  Real host_rank(size_t h,int r)const{
    const auto& n=hosts_[h];Real capacity=Real(n.cpu)*n.m.cpu_score.value();
    Real cpu=work_[r]/capacity;
    Real link=0;
    if(n.m.id!=data_id_){const auto& data=*std::find_if(hosts_.begin(),hosts_.end(),[&](const auto& x){return x.m.id==data_id_;});
      link=traffic_[r]*0.008L/std::min(n.m.bandwidth_mbps.value(),data.m.bandwidth_mbps.value())+Real(ops_[r])*n.m.rtt_ms.value();}
    return variant_=="compute_first"?cpu:variant_=="network_first"?link:cpu+link;
  }
  bool seed(const std::vector<int>& roles,size_t depth,std::vector<int>& sets,size_t& steps){
    if(depth==roles.size())return true;
    int r=roles[depth];std::vector<size_t> choices;
    for(size_t h=0;h<hosts_.size();++h)if(minimal_fit(h,sets[h]|(1<<r)))choices.push_back(h);
    std::sort(choices.begin(),choices.end(),[&](size_t a,size_t b){return std::tuple{host_rank(a,r),hosts_[a].m.id}<std::tuple{host_rank(b,r),hosts_[b].m.id};});
    for(auto h:choices){
      if(steps>=options_.construction_steps){construction_limited_=true;return false;}++steps;
      sets[h]|=1<<r;if(seed(roles,depth+1,sets,steps))return true;sets[h]^=1<<r;
      if(construction_limited_)return false;
    }
    return false;
  }
  std::optional<MachinePlan> build_host(size_t h,int roles)const{
    const auto& host=hosts_[h];if(!minimal_fit(h,roles))return std::nullopt;
    MachinePlan out{host.m.id,host.m.fixed_roles,{}};if(!roles)return out;
    int64_t free_ram=host.memory;double free_cpu=host.cpu;
    double quantum=std::min(0.5,host.cpu/static_cast<double>(std::popcount(static_cast<unsigned>(required_))));
    for(int r=0;r<3;++r)if(roles&(1<<r)){
      out.allocations.push_back({NAMES[r],NAMES[r]+"-m"+std::to_string(h+1),quantum,peak_[r],1,0});free_ram-=peak_[r];free_cpu-=quantum;
    }
    // Greedily give the next CPU increment to the role with the largest
    // estimated CPU backlog, adding its reserved RAM slot when needed.
    while(free_cpu>1e-12){
      size_t best=out.allocations.size();Real score=-1;double amount=0;bool extra_slot=false;
      for(size_t i=0;i<out.allocations.size();++i){const auto& a=out.allocations[i];int r=static_cast<int>(std::find(NAMES.begin(),NAMES.end(),a.role)-NAMES.begin());
        double delta=std::min(0.5,free_cpu);bool extra=a.cpu_cores+delta>static_cast<double>(a.slots);
        if(extra&&(a.slots>=std::min<int64_t>(1024,ops_[r])||free_ram<peak_[r]))delta=std::min(delta,std::max(0.0,static_cast<double>(a.slots)-a.cpu_cores));
        extra=a.cpu_cores+delta>static_cast<double>(a.slots);if(delta<=1e-12)continue;
        Real rank=work_[r]/(Real(a.cpu_cores)*host.m.cpu_score.value());
        if(rank>score){score=rank;best=i;amount=delta;extra_slot=extra;}
      }
      if(best==out.allocations.size())break;
      auto& a=out.allocations[best];a.cpu_cores+=amount;free_cpu-=amount;
      if(extra_slot){int r=static_cast<int>(std::find(NAMES.begin(),NAMES.end(),a.role)-NAMES.begin());++a.slots;a.memory_bytes+=peak_[r];free_ram-=peak_[r];}
    }
    // Compile uses direct object-store reads, not LocalCache. Disk cache is
    // divided only among the eval/special instances on this physical machine.
    Real weight=0;for(const auto& a:out.allocations){int r=static_cast<int>(std::find(NAMES.begin(),NAMES.end(),a.role)-NAMES.begin());weight+=working_set_[r];}
    int64_t cache=host.cache;
    for(auto& a:out.allocations){int r=static_cast<int>(std::find(NAMES.begin(),NAMES.end(),a.role)-NAMES.begin());Real w=working_set_[r];if(w<=0||weight<=0)continue;
      Real share=Real(cache)*w/weight;
      auto bytes=share>=Real(cache)?cache:static_cast<int64_t>(std::floor(share));a.cache_bytes=bytes;cache-=bytes;weight-=w;
    }
    return out;
  }
  Real proxy(const Candidate& c,size_t changed,const MachinePlan& replacement)const{
    std::array<Real,3> cpu{},link{};std::array<Real,3> rtt{};std::array<int,3> count{};
    const auto& data=*std::find_if(hosts_.begin(),hosts_.end(),[&](const auto& x){return x.m.id==data_id_;});
    for(size_t h=0;h<hosts_.size();++h){const auto& m=h==changed?replacement:c.machines[h];
      for(const auto& a:m.allocations){int r=static_cast<int>(std::find(NAMES.begin(),NAMES.end(),a.role)-NAMES.begin());cpu[r]+=Real(a.cpu_cores)*hosts_[h].m.cpu_score.value();
        link[r]+=hosts_[h].m.id==data_id_?data.m.bandwidth_mbps.value():std::min(data.m.bandwidth_mbps.value(),hosts_[h].m.bandwidth_mbps.value());
        rtt[r]+=hosts_[h].m.id==data_id_?0:hosts_[h].m.rtt_ms.value();++count[r];}
    }
    Real compute=0,network=0;
    for(int r=0;r<3;++r)if(required_&(1<<r)){
      require(cpu[r]>0&&count[r]>0,"proxy lost required role");compute=std::max(compute,work_[r]/cpu[r]);
      network+=traffic_[r]*0.008L/std::min(link[r],Real(data.m.bandwidth_mbps.value()))+Real(ops_[r])*rtt[r]/count[r];
    }
    return variant_=="compute_first"?compute:variant_=="network_first"?network:compute+network;
  }
  const Input& input_;GreedyOptions options_;std::string variant_,data_id_;
  std::vector<Host> hosts_;std::array<Real,3> work_{},traffic_{},working_set_{};std::array<int64_t,3> peak_{},ops_{};
  int required_{0};bool construction_limited_{false};
};
Json metrics(const Evaluation& e){auto j=Json::object();j.add("estimated_makespan_ms",json_object_new_double(e.makespan_ms.value()));j.add_int("estimated_download_bytes",e.download_bytes);return j;}
Json strings(const std::vector<std::string>& values){auto j=Json::array();for(const auto& x:values)json_object_array_add(j.get(),json_object_new_string(x.c_str()));return j;}
}  // namespace

GreedyResult solve_roles_greedy(const Input& input,GreedyOptions options){
  require(options.variant=="best"||has(VARIANTS,options.variant),"unknown role greedy variant");
  require(options.evaluations_per_variant>=1&&options.evaluations_per_variant<=512,"evaluation budget must be 1..512 per variant");
  require(options.construction_steps>=1&&options.construction_steps<=65536,"construction budget must be 1..65536");
  require(options.refinement_rounds<=16,"refinement round budget must be 0..16");
  options.evaluator.trace=false;
  GreedyResult out;out.options=options;out.inspection=inspect_evaluation_input(input);out.candidate=base_candidate(input);
  std::erase_if(out.inspection.diagnostics,[](const auto& s){return s.starts_with("P2 model inspection only:");});
  if(out.inspection.status!="model_ready"){
    out.status=out.inspection.status;out.candidate.status=out.status;
    for(const auto& x:out.inspection.missing_fields)out.candidate.missing_fields.emplace_back(x.path,x.reason);
    out.candidate.diagnostics=out.inspection.diagnostics;return out;
  }
  uint64_t count=0;for(const auto& d:out.inspection.demands){auto n=static_cast<uint64_t>(d.operations.value());if(n>options.evaluator.max_operations||count>options.evaluator.max_operations-n){
    out.status="model_limit";out.candidate.diagnostics.push_back("operation expansion exceeds evaluator limit; no role search run");return out;}count+=n;}
  const auto variants=options.variant=="best"?VARIANTS:std::vector<std::string>{options.variant};
  for(const auto& variant:variants){auto v=Builder(input,out.inspection,options,variant).run();out.evaluations+=v.evaluations;
    if(v.best&&(!out.evaluation||better(*v.best,*out.evaluation))){out.candidate=v.candidate;out.evaluation=v.best;}
    out.variants.push_back(std::move(v));
  }
  if(out.evaluation){out.status="ready";out.candidate.status="ready";out.candidate.has_estimated_metrics=true;out.candidate.iterations=static_cast<int64_t>(out.evaluations);}
  else{
    bool proven=std::any_of(out.variants.begin(),out.variants.end(),[](const auto& v){return v.status=="infeasible";});
    out.status=proven?"infeasible":std::any_of(out.variants.begin(),out.variants.end(),[](const auto& v){return v.status=="model_limit";})?"model_limit":"search_limit";
    out.candidate.status=proven?"infeasible":"draft";
    out.candidate.diagnostics.push_back(proven?"no minimal role cover fits allowed hosts and RAM":"no fully evaluated candidate within bounded search; feasibility not disproved");
  }
  return out;
}

std::string greedy_plan_json(const GreedyResult& r){
  const auto& c=r.candidate;auto j=Json::object();j.add_string("kind","role_deployment_plan");j.add_int("version",2);j.add_bool("example_only",false);
  j.add_string("input_sha256",c.input_sha256);j.add_string("algorithm","greedy");j.add_string("variant",c.variant);j.add_int("seed",0);j.add_int("iterations",static_cast<int64_t>(r.evaluations));
  j.add_string("runtime_policy",c.runtime_policy);j.add_string("status",c.status);
  auto ms=Json::array();for(const auto& m:c.machines){auto x=Json::object();x.add_string("machine_id",m.machine_id);x.add("fixed_roles",strings(m.fixed_roles));auto as=Json::array();
    for(const auto& a:m.allocations){auto v=Json::object();v.add_string("role",a.role);v.add_string("node_id",a.node_id);v.add("cpu_cores",json_object_new_double(a.cpu_cores));v.add_int("memory_bytes",a.memory_bytes);v.add_int("slots",a.slots);v.add_int("cache_bytes",a.cache_bytes);json_object_array_add(as.get(),v.release());}
    x.add("allocations",std::move(as));json_object_array_add(ms.get(),x.release());}j.add("machines",std::move(ms));
  if(r.evaluation)j.add("estimated_metrics",metrics(*r.evaluation));else j.add_null("estimated_metrics");
  auto assumptions=Json::array();const auto& source=r.evaluation?r.evaluation->inspection.assumptions:r.inspection.assumptions;
  for(const auto& a:source){auto x=Json::object();x.add_string("path",a.path);x.add_string("basis",a.basis);x.add("value",Json::parse(a.value_json));json_object_array_add(assumptions.get(),x.release());}
  auto a=Json::object();a.add_string("path","/machines");a.add_string("basis","P3.2 deterministic greedy: minimal role cover, CPU growth then bounded add/remove improvement; predictions require P4 environment checks");
  auto settings=Json::object();settings.add_string("selection",r.options.variant);settings.add_int("evaluations_per_variant",r.options.evaluations_per_variant);settings.add_int("construction_steps",r.options.construction_steps);settings.add_int("refinement_rounds",r.options.refinement_rounds);settings.add_int("max_operations",r.options.evaluator.max_operations);settings.add_int("max_dispatch_comparisons",r.options.evaluator.max_dispatch_comparisons);settings.add("cpu_growth_cores",json_object_new_double(0.5));settings.add_string("cache_policy","per-host working-set weights; compile gets zero cache");a.add("value",std::move(settings));json_object_array_add(assumptions.get(),a.release());j.add("assumptions",std::move(assumptions));
  auto missing=Json::array();for(const auto& x:r.inspection.missing_fields){auto v=Json::object();v.add_string("path",x.path);v.add_string("reason",x.reason);json_object_array_add(missing.get(),v.release());}j.add("missing_fields",std::move(missing));
  auto diagnostics=c.diagnostics;diagnostics.push_back("search_status="+r.status+"; runtime policy=cache_aware; offline role plan; activation requires validated runtime packages and control roster");j.add("diagnostics",strings(diagnostics));return j.dump();
}

std::string greedy_report_json(const GreedyResult& r){
  auto j=Json::object();j.add_string("kind","role_greedy_comparison");j.add_int("version",2);j.add_string("status",r.status);j.add_string("input_sha256",r.candidate.input_sha256);
  j.add_string("objective","estimated_makespan_ms");j.add_bool("deployment_executed",false);j.add_string("requested_variant",r.options.variant);j.add_int("evaluations_per_variant",r.options.evaluations_per_variant);j.add_int("evaluations",r.evaluations);
  if(r.evaluation){j.add_string("selected_variant",r.candidate.variant);j.add_string("configuration_sha256",r.evaluation->configuration_sha256);j.add("estimated_metrics",metrics(*r.evaluation));}
  else{j.add_null("selected_variant");j.add_null("configuration_sha256");j.add_null("estimated_metrics");}
  auto variants=Json::array();for(const auto& v:r.variants){auto x=Json::object();x.add_string("variant",v.variant);x.add_string("status",v.status);x.add_string("stop_reason",v.stop_reason);x.add_int("construction_steps",v.construction_steps);x.add_int("evaluations",v.evaluations);x.add_int("refinement_rounds",v.refinement_rounds);
    if(v.initial)x.add("initial_metrics",metrics(*v.initial));else x.add_null("initial_metrics");
    if(v.best){x.add("best_metrics",metrics(*v.best));x.add_string("configuration_sha256",v.best->configuration_sha256);}else{x.add_null("best_metrics");x.add_null("configuration_sha256");}
    auto trials=Json::array();for(const auto& t:v.trials){auto a=Json::object();a.add_string("move",t.move);a.add_string("status",t.status);a.add_string("configuration_sha256",t.configuration_sha256);if(t.makespan_ms)a.add("estimated_makespan_ms",json_object_new_double(*t.makespan_ms));else a.add_null("estimated_makespan_ms");json_object_array_add(trials.get(),a.release());}x.add("trials",std::move(trials));json_object_array_add(variants.get(),x.release());}j.add("variants",std::move(variants));
  j.add("plan",Json::parse(greedy_plan_json(r)));return j.dump();
}

int roles_greedy_cli(int argc,char** argv){
  try{
    std::string input,report;GreedyOptions options;std::set<std::string> seen;
    for(int i=2;i<argc;++i){std::string key=argv[i];require(key=="--input"||key=="--variant"||key=="--budget"||key=="--report","roles-greedy accepts --input, --variant, --budget, --report");require(seen.insert(key).second,"duplicate option");require(i+1<argc,"missing option value");std::string value=argv[++i];
      if(key=="--input")input=value;else if(key=="--report")report=value;else if(key=="--variant")options.variant=value;else{require(!value.empty()&&value.size()<=3&&value.find_first_not_of("0123456789")==std::string::npos,"budget must be integer 1..512");options.evaluations_per_variant=std::stoul(value);}}
    require(!input.empty(),"usage: algoos-plan roles-greedy --input v2.json [--variant best|balanced|compute_first|network_first] [--budget 32] [--report comparison.json]");
    if(!report.empty())require(std::filesystem::weakly_canonical(report)!=std::filesystem::weakly_canonical(input)&&
      (!std::filesystem::exists(report)||!std::filesystem::equivalent(report,input)),"report must not overwrite the input");
    auto result=solve_roles_greedy(read_input(input),options);
    if(!report.empty()){std::ofstream file(report,std::ios::binary);require(file.good(),"cannot open comparison report");file<<greedy_report_json(result)<<'\n';file.close();require(!file.fail(),"comparison report write failed");}
    std::cout<<greedy_plan_json(result)<<'\n';return result.status=="ready"?0:result.status=="needs_information"?2:1;
  }catch(const std::exception& e){auto j=Json::object();j.add_string("kind","role_planning_error");j.add_int("version",2);j.add_string("status","invalid_input");j.add_string("error",e.what());std::cout<<j.dump()<<'\n';return 1;}
}
}  // namespace algoos::planning::roles
