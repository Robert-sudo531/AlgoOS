#include "role_evaluator.hpp"
#include "algoos/protocol/json.hpp"
#include <algorithm>
#include <cmath>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <stdexcept>

using namespace algoos::planning::roles;
using algoos::protocol::Json;
namespace {
int checks = 0;
void check(bool ok, const std::string& label) { ++checks; if (!ok) throw std::runtime_error(label); }
void near(double a, double b, const char* label) { check(std::abs(a-b) < 1e-6 * std::max({1.0, std::abs(a), std::abs(b)}), label); }
template<class F> void rejected(F f, const char* label) {
  bool bad = false; try { f(); } catch (const InputError&) { bad = true; } check(bad, label);
}
struct Fixture { Input input; Candidate candidate; };
Fixture toy(bool special = false) {
  Input i; i.input_sha256 = "sha256:" + std::string(64,'a'); i.runtime_policy = "cache_aware"; i.reference_cpu = "synthetic reference";
  i.problem_count = 1; i.arrival_pattern = "batch"; i.cache_state = "cold";
  auto host = [](std::string id, std::vector<std::string> fixed, std::vector<std::string> allowed) {
    Machine m; m.id = id; m.cpu_cores = 8; m.reserved_cpu_cores = 1; m.memory_bytes = 1000000000;
    m.reserved_memory_bytes = 1000; m.cache_bytes = 1000000; m.cpu_score = 1; m.bandwidth_mbps = 1e100; m.rtt_ms = 0;
    m.fixed_roles = fixed; m.allowed_roles = allowed; return m;
  };
  i.machines = {host("control", {"control"}, {}), host("data", {"data"}, {}),
    host("worker", {}, {"compile", "eval", "special"})};
  Problem q; q.id = "toy"; q.judge_mode = special ? "special" : "normal"; q.expected_submissions = 1; q.test_case_count = 1;
  q.input_bytes_per_case = 0; q.output_bytes_per_case = 0; q.time_limit_ms = 1000; q.memory_limit_bytes = 1000000;
  q.compile = {10, 1000, "synthetic"}; q.eval = {20, 1000, "synthetic"};
  if (special) q.special = Cost{5, 1000, "synthetic"};
  q.artifacts = Artifacts{1, 1, 0, special ? Count(1) : Count{}, "synthetic"}; i.problems = {q};
  Candidate c; c.status = "draft"; c.example_only = true; c.input_sha256 = i.input_sha256; c.runtime_policy = i.runtime_policy;
  c.algorithm = "greedy"; c.variant = "manual";
  c.machines = {{"control", {"control"}, {}}, {"data", {"data"}, {}}, {"worker", {},
    {{"compile","compile-01",1,100000,1,10000},{"eval","eval-01",1,100000,1,10000}}}};
  if (special) c.machines[2].allocations.push_back({"special","special-01",1,100000,1,10000});
  return {i,c};
}
Evaluation run(const Fixture& f) { return evaluate(f.input, f.candidate, {.trace=true}); }
void invariants(const Evaluation& r, const Candidate& c) {
  check(r.status == "evaluated" && r.makespan_ms.has_value(), "evaluation completed");
  std::map<std::string,int64_t> slots;
  for (const auto& m : c.machines) for (const auto& a : m.allocations) slots[a.node_id] = a.slots;
  for (const auto& j : r.jobs) {
    check(j.ready_ms <= j.dispatch_ms && j.dispatch_ms <= j.cpu_start_ms && j.cpu_start_ms <= j.cpu_finish_ms && j.cpu_finish_ms <= j.finish_ms, "job timestamp order");
    if (j.dependency) check(r.jobs[*j.dependency].finish_ms <= j.ready_ms, "child waits for parent upload");
  }
  for (const auto& [node, maximum] : slots) {
    std::vector<std::pair<double,int>> events;
    for (const auto& j : r.jobs) if (j.node_id == node) { events.emplace_back(j.dispatch_ms,1); events.emplace_back(j.finish_ms,-1); }
    std::sort(events.begin(), events.end()); int busy = 0;
    for (const auto& [time, delta] : events) { (void)time; busy += delta; check(busy >= 0 && busy <= maximum, "slot and reserved RAM concurrency"); }
  }
  auto transfers = r.transfers;
  std::erase_if(transfers, [](const auto& t) { return t.direction == "local"; });
  std::sort(transfers.begin(), transfers.end(), [](const auto& a, const auto& b) { return a.start_ms < b.start_ms; });
  for (size_t i = 1; i < transfers.size(); ++i) check(transfers[i].start_ms >= transfers[i-1].finish_ms, "all workers/directions share data NIC");
}
void policy_vectors() {
  auto root = Json::array();
  for (int round = 0; round < 24; ++round) {
    std::vector<ReadyEval> cases{{0, 2, 2, 1000, "bin-a", "bundle-a"}, {1, 1, 1, round%3 ? 900.0 : 0.0, "bin-b", "bundle-b"}};
    std::vector<EvalNode> nodes{{0, "eval-b", 2, round%3, double((round%4)*200), {}}, {1, "eval-a", 1, (round/3)%2, double((round%2)*500), {}}};
    if (round%2) nodes[0].cached_ids.push_back("bin-a");
    if (round%3) nodes[1].cached_ids.push_back("bundle-b");
    auto j = Json::object(); auto cs = Json::array(); auto ns = Json::array();
    for (const auto& c : cases) {
      auto x = Json::object(); x.add_int("key", c.key); x.add_int("enqueue_seq", c.enqueue_seq); x.add_int("sequence", c.sequence);
      x.add("estimate_ms",json_object_new_double(c.estimate_ms)); x.add_string("bin_hash",c.bin_id);x.add_string("bundle_hash",c.bundle_id);json_object_array_add(cs.get(),x.release());
    }
    for (const auto& n : nodes) {
      auto x=Json::object();x.add_int("key",n.key);x.add_string("node_id",n.node_id);x.add_int("slots",n.slots);x.add_int("running",n.running);x.add("load_score",json_object_new_double(n.load_score));
      auto ids=Json::array();for(const auto& id:n.cached_ids) json_object_array_add(ids.get(),json_object_new_string(id.c_str())); x.add("cached_hashes",std::move(ids));json_object_array_add(ns.get(),x.release());
    }
    j.add("cases",std::move(cs));j.add("nodes",std::move(ns));
    auto choice=choose_eval(cases,nodes);
    if(choice){auto x=Json::object();x.add_int("case",choice->job);x.add_int("node",choice->node);x.add("score",json_object_new_double(choice->score));x.add_bool("cache_hit",choice->cache_hit);j.add("choice",std::move(x));}
    else j.add_null("choice");
    json_object_array_add(root.get(),j.release());
  }
  std::cout<<root.dump()<<'\n';
}
}  // namespace

int main(int argc,char** argv) try {
  if (argc == 2 && std::string(argv[1]) == "--policy-vectors") { policy_vectors(); return 0; }
  check(argc == 2,"examples directory required"); std::filesystem::path base(argv[1]);
  auto f = toy(); auto normal = run(f);
  near(normal.makespan_ms.value(),30,"hand calculation compile -> eval");
  check(normal.download_bytes==2 && normal.upload_bytes==1,"source + binary transfers counted separately from upload");
  check(normal.jobs.size()==2 && normal.roles[0].operations==1 && normal.roles[1].operations==1,"normal operation counts"); invariants(normal,f.candidate);
  auto s = toy(true); auto special = run(s); near(special.makespan_ms.value(),35,"hand calculation compile -> eval -> special");
  check(special.download_bytes==3 && special.upload_bytes==1,"checker transfer and empty output");invariants(special,s.candidate);

  f = toy(); f.input.problems[0].test_case_count = 2; auto& a = f.candidate.machines[2].allocations[1];a.slots=2;
  auto shared=run(f);near(shared.makespan_ms.value(),50,"two slots share one CPU core");invariants(shared,f.candidate);
  a.cpu_cores=2;auto two=run(f);near(two.makespan_ms.value(),30,"two core quota supports two compute slots");
  check(two.configuration_sha256!=shared.configuration_sha256,"resource change gets a different configuration fingerprint");
  a.slots=1;auto single=run(f);near(single.makespan_ms.value(),50,"one serial job cannot consume two CPU cores");
  a.cpu_cores=0.5;auto half=run(f);near(half.makespan_ms.value(),90,"fractional quota slows CPU service");
  f.input.machines[2].cpu_score=2;auto fast=run(f);near(fast.makespan_ms.value(),45,"relative single-core CPU calibration");

  f=toy(); f.input.problems[0].eval.cpu_ms=40;
  { auto q=f.input.problems[0];q.id="toy_b";q.eval.cpu_ms=10;f.input.problems.push_back(q);f.input.problem_count=2; }
  f.candidate.machines[2].allocations[1].slots=2;
  auto changing=run(f);near(changing.makespan_ms.value(),60,"CPU shares change when a second job arrives and later finishes");invariants(changing,f.candidate);
  f.candidate.machines[2].allocations[1].cpu_cores=2;
  near(run(f).makespan_ms.value(),50,"independent single-core jobs retain their one-core cap");

  f=toy();f.input.problems[0].compile.cpu_ms=0.25;f.input.problems[0].eval.cpu_ms=0.5;
  near(run(f).makespan_ms.value(),0.75,"positive sub-ms estimates are not normalized");
  f.input.problems[0].compile.cpu_ms=0;f.input.problems[0].eval.cpu_ms=0;
  auto zero=run(f);near(zero.makespan_ms.value(),2,"measured zero CPU normalized explicitly");check(!zero.inspection.assumptions.empty(),"normalization/scenario assumptions recorded");

  f=toy();f.input.problems[0].expected_submissions=2;f.input.arrival_pattern="uniform";f.input.window_ms=100;
  auto arrivals=run(f);near(arrivals.makespan_ms.value(),130,"uniform arrivals not all released at time zero");invariants(arrivals,f.candidate);
  f.input.problems[0].expected_submissions=0;f.input.problems[0].artifacts.reset();
  auto empty=run(f);near(empty.makespan_ms.value(),0,"known zero demand has zero makespan");check(empty.jobs.empty(),"zero demand creates no tasks");

  f=toy();f.input.problems[0].expected_submissions=2;f.input.problems[0].input_bytes_per_case=100;f.input.problems[0].artifacts->answer_bytes_per_case=50;
  auto warm=run(f);check(warm.download_bytes==154,"same problem input/answer reused across submissions; binaries distinct");
  check(warm.roles[1].cache_hits==2,"read cache hits counted");
  f.candidate.machines[2].allocations[1].cache_bytes=0;auto cold=run(f);check(cold.download_bytes==304,"no cache repeats downloads");
  check(cold.download_bytes>warm.download_bytes,"cache changes byte estimate");
  f.candidate.machines[2].allocations[1].cache_bytes=50;auto evicted=run(f);check(evicted.download_bytes>=warm.download_bytes,"oversize objects not retained");
  f=toy();f.input.problems[0].expected_submissions=2;f.input.problems[0].test_case_count=2;f.input.problems[0].input_bytes_per_case=100;
  f.candidate.machines[2].allocations[1].cache_bytes=201;
  check(run(f).download_bytes==204,"cache reads do not refresh write-time FIFO eviction order");

  f=toy(true);f.input.problems[0].input_bytes_per_case=100;f.input.problems[0].artifacts->answer_bytes_per_case=50;f.input.problems[0].output_bytes_per_case=20;
  auto io=run(f);check(io.download_bytes==323 && io.upload_bytes==21,"special input/answer/output/checker downloads and output upload");
  f.input.machines[1].bandwidth_mbps=1;f.input.machines[2].bandwidth_mbps=100;
  auto slow=run(f);near(slow.makespan_ms.value(),35+0.008*344,"shared data bottleneck counts both transfer directions");
  f.input.machines[1].bandwidth_mbps=100;f.input.machines[2].bandwidth_mbps=1;
  near(run(f).makespan_ms.value(),slow.makespan_ms.value(),"execution NIC bottleneck also enforced");
  f.input.machines[2].rtt_ms=2;auto latency=run(f);near(latency.makespan_ms.value(),slow.makespan_ms.value()+20,"one RTT per nonempty object request");invariants(latency,f.candidate);

  f=toy();f.input.machines[1].allowed_roles={"compile","eval"};f.candidate.machines[1].allocations=f.candidate.machines[2].allocations;f.candidate.machines[2].allocations.clear();
  auto local=run(f);check(local.download_bytes==0 && local.upload_bytes==0 && local.local_object_bytes==3,"data co-location consumes no NIC bytes");near(local.makespan_ms.value(),30,"local storage latency explicitly omitted");
  f=toy();f.candidate.machines[2].allocations[1].memory_bytes=1;
  auto lowram=run(f);check(lowram.status=="infeasible" && !lowram.makespan_ms,"insufficient per-slot RAM rejected before simulation");
  f=toy();f.candidate.machines[2].allocations[1].cpu_cores=8;
  check(run(f).status=="infeasible","co-located role CPU sums obey host reserve");
  f=toy();f.input.problems[0].artifacts.reset();auto unknown=run(f);
  check(unknown.status=="needs_information" && !unknown.makespan_ms,"absent artifact sizes not zero/free transfers");
  f=toy();f.input.problems[0].artifacts->binary_bytes.reset();check(run(f).status=="needs_information","unknown binary size explicit");
  f=toy(true);f.input.problems[0].artifacts->checker_bytes.reset();check(run(f).status=="needs_information","unknown checker size explicit");
  f=toy();f.input.machines[2].memory_bytes.reset();check(run(f).status=="needs_information","unknown physical memory still blocks evaluation");
  f=toy();auto limited=evaluate(f.input,f.candidate,{.trace=true,.max_operations=1});
  check(limited.status=="model_limit" && !limited.makespan_ms && limited.jobs.empty(),"expansion cap produces no partial metrics");
  limited=evaluate(f.input,f.candidate,{.trace=true,.max_operations=20000,.max_dispatch_comparisons=0});
  check(limited.status=="model_limit" && !limited.makespan_ms && limited.roles.empty() && limited.transfers.empty(),"dispatch limit discards partial evaluation");
  f.candidate.input_sha256="sha256:"+std::string(64,'b');rejected([&]{run(f);},"exact input binding remains required");

  Fixture example{read_input((base/"role_input_evaluation.json").string()),read_candidate((base/"role_candidate_evaluation.json").string())};
  auto real=run(example);invariants(real,example.candidate);check(real.jobs.size()==270,"sample has 50 compile + 190 eval + 30 special operations");
  auto repeat=run(example);check(evaluation_json(real,true)==evaluation_json(repeat,true),"same input/candidate has byte-identical deterministic evaluation");
  std::reverse(example.candidate.machines.begin(),example.candidate.machines.end());
  for(auto& m:example.candidate.machines) std::reverse(m.allocations.begin(),m.allocations.end());
  auto reordered=run(example);check(reordered.configuration_sha256==real.configuration_sha256 && reordered.makespan_ms==real.makespan_ms,"candidate list order does not change resource fingerprint or prediction");
  check(real.roles[0].cpu_work_ms==21000 && real.roles[1].cpu_work_ms==17300 && real.roles[2].cpu_work_ms==750,"P2 aggregate reference CPU totals preserved");
  check(real.inspection.candidate_status=="reference_only","evaluated manual candidate remains reference-only");
  auto no_trace=evaluate(example.input,example.candidate);check(no_trace.jobs.empty()&&no_trace.transfers.empty(),"default report omits synthetic task trace");
  auto parsed=Json::parse(evaluation_json(real));json_object* found=nullptr;
  check(!json_object_object_get_ex(parsed.get(),"assignments",&found),"evaluation contains no deployable task assignment table");
  check(!json_object_object_get_ex(parsed.get(),"synthetic_trace",&found),"trace is opt-in");
  check(!json_object_get_boolean(json_object_object_get(parsed.get(),"deployment_ready")),"prediction does not mark deployment ready");
  std::cout<<"P3.1 evaluator checks passed: "<<checks<<"\n";
  return 0;
} catch(const std::exception& e){std::cerr<<"P3.1 evaluator failure: "<<e.what()<<'\n';return 1;}
