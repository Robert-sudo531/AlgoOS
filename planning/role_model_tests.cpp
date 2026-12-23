#include "role_model.hpp"
#include "algoos/protocol/json.hpp"

#include <chrono>
#include <cmath>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <limits>
#include <stdexcept>

using namespace algoos::planning::roles;
using algoos::protocol::Json;
namespace fs = std::filesystem;
namespace {
int checks = 0;
void check(bool ok, const char* label) {
  ++checks; if (!ok) throw std::runtime_error(label);
}
template<class F> void rejected(F fn, const char* label) {
  bool failed = false; try { fn(); } catch (const InputError&) { failed = true; }
  check(failed, label);
}
std::string contents(const fs::path& p) {
  std::ifstream f(p, std::ios::binary); return {(std::istreambuf_iterator<char>(f)), {}};
}
struct Temp {
  fs::path dir = fs::temp_directory_path() / ("algoos-role-model-" + std::to_string(std::chrono::steady_clock::now().time_since_epoch().count()));
  Temp() { fs::create_directory(dir); }
  ~Temp() { std::error_code ec; fs::remove_all(dir, ec); }
  fs::path write(const std::string& wire) { auto p = dir / "input.json"; std::ofstream(p) << wire; return p; }
};
json_object* get(json_object* v, const char* key) { json_object* out = nullptr; json_object_object_get_ex(v, key, &out); return out; }
json_object* item(json_object* v, const char* key, size_t i) { return json_object_array_get_idx(get(v, key), i); }
void set(json_object* v, const char* key, json_object* value) { json_object_object_add(v, key, value); }
bool has_missing(const Inspection& r, const std::string& path) {
  for (const auto& m : r.missing_fields) if (m.path == path) return true; return false;
}
}  // namespace

int main(int argc, char** argv) try {
  check(argc == 2, "need examples directory"); fs::path base = argv[1]; Temp tmp;
  auto complete_path = base / "role_input_complete.json";
  auto complete = read_input(complete_path.string()); auto report = inspect(complete);
  check(report.status == "model_ready", "complete input can feed P3");
  check(report.required_roles.size() == 3, "role coverage inferred from known workload");
  check(report.demands[0].operations == Count(50), "one compilation per submission");
  check(report.demands[1].operations == Count(190), "eval jobs equal submissions times tests");
  check(report.demands[2].operations == Count(30), "only special cases add checker work");
  check(report.demands[0].reference_cpu_work_ms == Measure(21000), "reference compile CPU work");
  check(report.demands[1].reference_cpu_work_ms == Measure(17300), "reference eval CPU work");
  check(report.demands[2].reference_cpu_work_ms == Measure(750), "reference checker CPU work");
  check(report.workloads[0].logical_io_bytes == Count(10496000), "logical IO volume is not S3 total");
  check(report.resources[2].available_cpu_cores == Measure(3.5), "subtract system CPU reservation");
  check(report.resources[2].available_memory_bytes == Count(complete.machines[2].memory_bytes.value() - 256 * 1024 * 1024), "subtract system RAM reservation");
  auto json = Json::parse(to_json(complete, report));
  check(!json_object_get_boolean(get(json.get(), "deployment_ready")), "inspection never claims deployment-ready");
  check(get(json.get(), "assignments") == nullptr, "inspection contains no task placements");

  auto partial = read_input((base / "role_input_partial.json").string()); auto pr = inspect(partial);
  check(pr.status == "needs_information", "partial input stays explicit");
  check(has_missing(pr, "/machines/4/memory_bytes"), "missing hard RAM identified");
  check(has_missing(pr, "/problems/0/costs/eval/cpu_ms"), "unknown CPU cost not replaced with time limit");
  check(!partial.machines[4].memory_bytes && !partial.problems[0].eval.cpu_ms, "raw unknowns remain optional");
  check(!pr.demands[1].reference_cpu_work_ms, "unknown role work not reported as zero");
  auto pjson = Json::parse(to_json(partial, pr));
  check(get(item(pjson.get(), "machine_resources", 4), "available_memory_bytes") == nullptr, "unknown memory serialized as null");

  auto multi = read_input((base / "role_input_multi_role.json").string());
  auto reference = read_candidate((base / "role_output_reference.json").string());
  auto valid = inspect_candidate(multi, reference);
  check(valid.status == "model_ready" && valid.candidate_status == "reference_only", "manual multi-role example is reference-only");
  check(reference.machines[2].allocations.size() == 2, "one machine hosts two roles");
  check(reference.machines[2].allocations[1].slots == 2 && reference.machines[2].allocations[1].cpu_cores == 1.5, "slots do not equal CPU core budgets");

  auto bad = reference; bad.machines[2].allocations[1].cpu_cores = 3;
  check(inspect_candidate(multi, bad).status == "infeasible", "combined role CPU cannot exceed host budget");
  bad = reference; bad.machines[2].allocations[0].memory_bytes = 3LL * 1024 * 1024 * 1024;
  bad.machines[2].allocations[1].memory_bytes = 2LL * 1024 * 1024 * 1024;
  check(inspect_candidate(multi, bad).status == "infeasible", "combined role RAM cannot exceed host budget");
  bad = reference; bad.machines[2].allocations[0].cache_bytes = 2LL * 1024 * 1024 * 1024;
  check(inspect_candidate(multi, bad).status == "infeasible", "disk cache combined per host");
  bad = reference; bad.machines[2].allocations[1].memory_bytes = 64LL * 1024 * 1024;
  check(inspect_candidate(multi, bad).status == "infeasible", "concurrent slots share allocated role RAM");
  bad = reference; bad.machines[3].allocations.pop_back();
  check(inspect_candidate(multi, bad).status == "infeasible", "required checker role cannot disappear");
  bad = reference; bad.machines[0].fixed_roles.clear();
  rejected([&] { inspect_candidate(multi, bad); }, "fixed control location preserved");
  bad = reference; bad.machines[2].allocations[0].role = "special";
  rejected([&] { inspect_candidate(multi, bad); }, "role must be allowed on host");
  bad = reference; bad.machines[2].allocations[1].node_id = "compile-01";
  rejected([&] { inspect_candidate(multi, bad); }, "node role prefix checked");
  bad = reference; bad.machines[3].allocations[0].node_id = "eval-01";
  rejected([&] { inspect_candidate(multi, bad); }, "global instance IDs unique across hosts");
  bad = reference; bad.machines[2].allocations[1].slots = 0;
  rejected([&] { inspect_candidate(multi, bad); }, "no divide-by-zero slot budget");
  bad = reference; bad.machines[2].allocations[0].cpu_cores = std::numeric_limits<double>::infinity();
  rejected([&] { inspect_candidate(multi, bad); }, "finite CPU budgets only");
  bad = reference; bad.input_sha256 = "sha256:" + std::string(64, '0');
  rejected([&] { inspect_candidate(multi, bad); }, "candidate binds exact raw input bytes");
  bad = reference; bad.status = "ready";
  rejected([&] { inspect_candidate(multi, bad); }, "manual reference never ready");

  auto mutate = [&](auto fn) { auto j = Json::parse(contents(complete_path)); fn(j.get()); return tmp.write(j.dump()); };
  rejected([&] { read_input(mutate([](auto j) { set(j, "runtime_policy", json_object_new_string("anneal")); }).string()); }, "runtime strategy must remain control cache-aware");
  rejected([&] { read_input(mutate([](auto j) { set(j, "assignments", json_object_new_array()); }).string()); }, "v2 has no task assignments");
  rejected([&] { read_input(mutate([](auto j) { set(item(j, "machines", 2), "cpu_cores", json_object_new_boolean(true)); }).string()); }, "boolean is not core count");
  rejected([&] { read_input(mutate([](auto j) { set(item(j, "machines", 2), "machine_id", json_object_new_string("control-host")); }).string()); }, "duplicate machine rejected");
  rejected([&] { read_input(mutate([](auto j) { set(item(j, "machines", 2), "machine_id", json_object_new_string("worker\n")); }).string()); }, "identifier must use ASCII name characters only");
  rejected([&] { read_input(mutate([](auto j) { set(get(item(j, "problems", 0), "size_parameters"), "1n", json_object_new_int(10)); }).string()); }, "size parameter must start with a letter");
  rejected([&] { read_input(mutate([](auto j) { set(item(j, "problems", 1), "problem_id", json_object_new_string("demo_normal")); }).string()); }, "duplicate problem rejected");
  rejected([&] { read_input(mutate([](auto j) { set(get(item(j, "machines", 2), "reserved_resources"), "cpu_cores", json_object_new_double(5)); }).string()); }, "reservation cannot exceed total");
  rejected([&] { read_input(mutate([](auto j) { set(get(j, "workload"), "problem_count", json_object_new_int(1)); }).string()); }, "contradictory problem count rejected");
  rejected([&] { read_input(mutate([](auto j) { set(get(j, "workload"), "window_ms", json_object_new_int(1000)); }).string()); }, "batch window not applicable");
  rejected([&] { read_input(mutate([](auto j) { set(get(item(j, "problems", 0), "costs"), "special", json_object_new_object()); }).string()); }, "ordinary problem cannot claim checker cost");
  rejected([&] { read_input(tmp.write("{\"version\":2,\"version\":2}").string()); }, "duplicate JSON keys rejected");
  rejected([&] { read_input(tmp.write("{\"value\":NaN}").string()); }, "NaN rejected");
  rejected([&] { read_input(tmp.write("{\"value\":1e999}").string()); }, "overflowing floating JSON rejected");
  rejected([&] { read_input(tmp.write("{\"value\":9223372036854775808}").string()); }, "int64 overflow rejected");
  rejected([&] { read_input(tmp.write(contents(complete_path) + " {}").string()); }, "trailing JSON rejected");
  rejected([&] { read_input(tmp.write("{\"value\":\"\xff\"}").string()); }, "invalid UTF-8 rejected");
  rejected([&] { read_input(tmp.write("{\"cpu_cores\\u0000hidden\":4}").string()); }, "escaped NUL cannot hide object key suffix");
  auto nul_literal = mutate([](auto j) { set(j, "description", json_object_new_string("literal \\u0000 documentation")); });
  check(read_input(nul_literal.string()).description == "literal \\u0000 documentation", "escaped backslash is not decoded NUL");

  auto idle = complete;
  for (auto& q : idle.problems) { q.expected_submissions = 0; q.test_case_count.reset(); q.eval.cpu_ms.reset(); }
  auto ir = inspect(idle);
  check(ir.status == "model_ready" && ir.required_roles.empty(), "known zero demand does not become unknown");
  check(ir.demands[1].operations == Count(0), "zero volume remains zero");
  auto overflow = complete; overflow.problems[0].expected_submissions = std::numeric_limits<int64_t>::max();
  rejected([&] { inspect(overflow); }, "workload product cannot silently overflow");
  auto soft = complete; soft.problems[0].time_complexity.reset(); soft.problems[0].space_complexity.reset();
  check(inspect(soft).status == "model_ready", "calibrated costs can be used without complexity description");
  soft = complete; soft.machines[2].cache_bytes.reset(); soft.cache_state = "unknown";
  auto sr = inspect(soft);
  check(sr.status == "model_ready" && sr.assumptions.size() == 2 && sr.resources[2].effective_cache_bytes == Count(0), "unknown cache has explicit conservative assumptions");
  auto cache_unknown = multi; cache_unknown.machines[2].cache_bytes.reset();
  check(inspect_candidate(cache_unknown, reference).status == "needs_information", "candidate cache on unknown capacity needs information, not a false infeasible verdict");
  soft = complete; soft.problems[0].eval.cpu_ms = 0;
  auto zr = inspect(soft);
  check(zr.status == "model_ready" && !zr.assumptions.empty() && soft.problems[0].eval.cpu_ms == Measure(0), "zero-ms normalization recorded without modifying raw input");
  auto insufficient = complete; insufficient.machines[5].allowed_roles.clear();
  check(inspect(insufficient).status == "infeasible", "static missing role reported without optimizer");
  auto uniform_path = mutate([](auto j) { set(get(j, "workload"), "arrival_pattern", json_object_new_string("uniform")); });
  auto uniform = inspect(read_input(uniform_path.string()));
  check(uniform.status == "needs_information" && has_missing(uniform, "/workload/window_ms"), "uniform unknown window is missing information, not zero");

  NetworkCalendar net(multi);
  auto t1 = net.reserve("worker-a", 1000000, 0);
  auto t2 = net.reserve("worker-a", 1000000, 0);
  auto t3 = net.reserve("worker-b", 1000000, 0);
  check(std::abs(t1.finish_ms - 9) < 1e-9, "Mbit/s conversion and RTT");
  check(t2.start_ms == t1.finish_ms, "co-located roles share one machine NIC");
  check(t3.start_ms == t2.finish_ms && std::abs(t3.finish_ms - 108) < 1e-9, "different workers share data NIC bottleneck");
  check(t3.shared_links.size() == 2, "network records participating shared resources");
  multi.machines[2].bandwidth_mbps.reset(); NetworkCalendar unknown(multi);
  rejected([&] { unknown.reserve("worker-a", 1, 0); }, "unknown bandwidth not treated as infinite/free");
  check(unknown.reserve("worker-a", 0, 3).finish_ms == 3, "zero-byte transfer needs no artificial delay");
  rejected([&] { unknown.reserve("eval-01", 100, 0); }, "network keyed by machine, not Worker ID");
  rejected([&] { unknown.reserve("worker-a", -1, 0); }, "negative byte count rejected");
  std::cout << "P2 role-model checks passed: " << checks << "\n";
  return 0;
} catch (const std::exception& e) { std::cerr << "P2 role-model failure: " << e.what() << '\n'; return 1; }
