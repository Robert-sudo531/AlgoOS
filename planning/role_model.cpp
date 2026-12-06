#include "role_model.hpp"

#include "algoos/protocol/digest.hpp"
#include "algoos/protocol/json.hpp"

#include <algorithm>
#include <cmath>
#include <fstream>
#include <iostream>
#include <limits>
#include <set>
#include <sstream>
#include <string_view>

namespace algoos::planning::roles {
namespace {
using J = json_object*;
using algoos::protocol::Json;
constexpr int64_t MAX_COUNT = std::numeric_limits<int64_t>::max();
const std::set<std::string> EXEC{"compile", "eval", "special"};
const std::set<std::string> BASE{"control", "data"};
bool ascii_letter(unsigned char c) {
  return (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z');
}
bool name_char(unsigned char c) { return ascii_letter(c) || (c >= '0' && c <= '9') || c == '_'; }
bool valid_id(const std::string& s) {
  return !s.empty() && s.size() <= 64 && std::all_of(s.begin(), s.end(), [](unsigned char c) {
    return name_char(c) || c == '-';
  });
}
bool valid_size_key(const std::string& s) {
  return !s.empty() && s.size() <= 32 && ascii_letter(s.front()) && std::all_of(s.begin(), s.end(), name_char);
}

void require(bool yes, const std::string& path, const std::string& reason) {
  if (!yes) throw InputError(path + ": " + reason);
}
std::string at(const std::string& p, const std::string& k) { return p + "/" + k; }
size_t chars(const std::string& s) {
  return static_cast<size_t>(std::count_if(s.begin(), s.end(), [](unsigned char c) {
    return (c & 0xc0) != 0x80;
  }));
}
void finite_tree(J v) {
  if (!v) return;
  if (json_object_is_type(v, json_type_double))
    require(std::isfinite(json_object_get_double(v)), "/", "non-finite JSON number");
  if (json_object_is_type(v, json_type_array)) {
    for (size_t i = 0; i < json_object_array_length(v); ++i)
      finite_tree(json_object_array_get_idx(v, i));
  } else if (json_object_is_type(v, json_type_object)) {
    json_object_object_foreach(v, key, value) { (void)key; finite_tree(value); }
  }
}
Json load(const std::string& path, std::string* raw = nullptr) {
  std::ifstream file(path, std::ios::binary);
  require(file.good(), "/", "cannot open input: " + path);
  std::string wire((std::istreambuf_iterator<char>(file)), {});
  require(wire.size() <= 16 * 1024 * 1024, "/", "JSON file exceeds 16 MiB");
  // Reject decoded NUL as well as raw NUL, including NUL in object keys.
  // Skip escaped backslashes so literal text "\\u0000" remains valid.
  for (size_t i = 0; i + 1 < wire.size(); ++i) {
    if (wire[i] != '\\') continue;
    ++i;
    require(wire[i] != 'u' || wire.substr(i + 1, 4) != "0000", "/", "NUL in JSON text");
  }
  try {
    auto value = Json::parse(wire);
    finite_tree(value.get());
    if (raw) *raw = std::move(wire);
    return value;
  } catch (const std::exception& e) { throw InputError("/: " + std::string(e.what())); }
}
void object(J v, const std::string& p, std::initializer_list<const char*> keys) {
  require(v && json_object_is_type(v, json_type_object), p, "expected object");
  std::set<std::string> allowed;
  for (auto k : keys) allowed.insert(k);
  json_object_object_foreach(v, key, value) {
    (void)value;
    require(allowed.contains(key), at(p, key), "unknown field");
  }
}
J field(J v, const char* key, const std::string& p) {
  J found = nullptr;
  require(json_object_object_get_ex(v, key, &found), at(p, key), "required field is absent; use null for unknown");
  return found;
}
std::string text(J v, const std::string& p, size_t maximum = 256) {
  require(v && json_object_is_type(v, json_type_string), p, "expected string");
  std::string s(json_object_get_string(v), static_cast<size_t>(json_object_get_string_len(v)));
  require(!s.empty() && chars(s) <= maximum && s.find('\0') == std::string::npos,
          p, "invalid string length or NUL");
  return s;
}
std::optional<std::string> maybe_text(J v, const std::string& p, size_t n = 256) {
  if (!v) return std::nullopt;
  return text(v, p, n);
}
std::string identifier(J v, const std::string& p) {
  auto s = text(v, p, 64);
  require(valid_id(s), p, "invalid identifier");
  return s;
}
double number(J v, const std::string& p, double minimum = 0, bool exclusive = false) {
  require(v && (json_object_is_type(v, json_type_double) || json_object_is_type(v, json_type_int)),
          p, "expected number, not boolean/string");
  double n = json_object_get_double(v);
  require(std::isfinite(n) && (exclusive ? n > minimum : n >= minimum), p, "number outside range");
  return n;
}
Measure maybe_number(J v, const std::string& p, double min = 0, bool exclusive = false) {
  return v ? Measure(number(v, p, min, exclusive)) : std::nullopt;
}
int64_t count(J v, const std::string& p, int64_t minimum = 0) {
  require(v && (json_object_is_type(v, json_type_int) || json_object_is_type(v, json_type_double)),
          p, "expected integer, not boolean/string");
  if (json_object_is_type(v, json_type_int)) {
    auto n = json_object_get_int64(v); require(n >= minimum, p, "integer outside range"); return n;
  }
  auto n = number(v, p, static_cast<double>(minimum));
  require(std::floor(n) == n && n < std::ldexp(1.0, 63), p, "integer outside int64 range");
  return static_cast<int64_t>(n);
}
Count maybe_count(J v, const std::string& p, int64_t minimum = 0) {
  return v ? Count(count(v, p, minimum)) : std::nullopt;
}
bool boolean(J v, const std::string& p) {
  require(v && json_object_is_type(v, json_type_boolean), p, "expected boolean");
  return json_object_get_boolean(v);
}
std::string choice(J v, const std::string& p, const std::set<std::string>& values) {
  auto s = text(v, p); require(values.contains(s), p, "unsupported value"); return s;
}
std::vector<J> array(J v, const std::string& p, size_t minimum = 0, size_t maximum = 100000) {
  require(v && json_object_is_type(v, json_type_array), p, "expected array");
  auto n = json_object_array_length(v); require(n >= minimum && n <= maximum, p, "invalid array length");
  std::vector<J> result;
  for (size_t i = 0; i < n; ++i) result.push_back(json_object_array_get_idx(v, i));
  return result;
}
std::vector<std::string> roles(J v, const std::string& p, const std::set<std::string>& values) {
  std::vector<std::string> out; std::set<std::string> seen;
  for (auto r : array(v, p)) {
    auto s = choice(r, p, values); require(seen.insert(s).second, p, "duplicate role"); out.push_back(s);
  }
  return out;
}
Cost cost(J v, const std::string& p) {
  object(v, p, {"cpu_ms", "memory_bytes", "source"});
  return {maybe_number(field(v, "cpu_ms", p), at(p, "cpu_ms")),
          maybe_count(field(v, "memory_bytes", p), at(p, "memory_bytes"), 1),
          text(field(v, "source", p), at(p, "source"), 180)};
}
int64_t plus(int64_t a, int64_t b, const std::string& p) {
  require(a <= MAX_COUNT - b, p, "integer sum overflows"); return a + b;
}
int64_t times(int64_t a, int64_t b, const std::string& p) {
  require(a == 0 || b <= MAX_COUNT / a, p, "integer product overflows"); return a * b;
}
bool includes(const std::vector<std::string>& a, const std::string& b) {
  return std::find(a.begin(), a.end(), b) != a.end();
}
void missing(Inspection& r, const std::string& path, const std::string& reason) {
  if (std::none_of(r.missing_fields.begin(), r.missing_fields.end(), [&](const auto& x) { return x.path == path; }))
    r.missing_fields.push_back({path, reason});
  if (r.status != "infeasible") r.status = "needs_information";
}
void impossible(Inspection& r, const std::string& reason) {
  r.status = "infeasible"; r.diagnostics.push_back(reason);
}
void add(Count& total, Count n, const std::string& p) {
  total = total && n ? Count(plus(*total, *n, p)) : std::nullopt;
}
void add(Measure& total, Measure n, const std::string& p) {
  if (!total || !n) { total.reset(); return; }
  double sum = *total + *n; require(std::isfinite(sum), p, "CPU work estimate overflows"); total = sum;
}
Json strings(const std::vector<std::string>& values) {
  auto a = Json::array(); for (const auto& s : values) json_object_array_add(a.get(), json_object_new_string(s.c_str())); return a;
}
void optional(Json& j, const char* key, Count value) {
  if (value) j.add_int(key, *value); else j.add_null(key);
}
void optional(Json& j, const char* key, Measure value) {
  if (value) j.add(key, json_object_new_double(*value)); else j.add_null(key);
}
}  // namespace

Input read_input(const std::string& path) {
  std::string raw; auto doc = load(path, &raw); auto root = doc.get();
  object(root, "", {"kind", "version", "description", "reference_cpu", "runtime_policy", "machines", "problems", "workload"});
  require(text(field(root, "kind", ""), "/kind") == "role_planning_input", "/kind", "not a role-planning input");
  require(count(field(root, "version", ""), "/version") == 2, "/version", "expected version 2");
  Input input;
  input.description = text(field(root, "description", ""), "/description", 500);
  input.reference_cpu = maybe_text(field(root, "reference_cpu", ""), "/reference_cpu", 180);
  input.runtime_policy = choice(field(root, "runtime_policy", ""), "/runtime_policy", {"cache_aware"});
  input.input_sha256 = algoos::protocol::hash_field(raw);
  auto machines = array(field(root, "machines", ""), "/machines", 1, 4096);
  std::set<std::string> ids; size_t control_count = 0, data_count = 0;
  for (size_t i = 0; i < machines.size(); ++i) {
    auto v = machines[i]; auto p = "/machines/" + std::to_string(i);
    object(v, p, {"machine_id", "cpu_cores", "cpu_score", "memory_bytes", "cache_bytes", "network", "reserved_resources", "fixed_roles", "allowed_roles"});
    Machine m;
    m.id = identifier(field(v, "machine_id", p), at(p, "machine_id"));
    require(ids.insert(m.id).second, p, "duplicate machine_id");
    m.cpu_cores = maybe_count(field(v, "cpu_cores", p), at(p, "cpu_cores"), 1);
    m.cpu_score = maybe_number(field(v, "cpu_score", p), at(p, "cpu_score"), 0, true);
    m.memory_bytes = maybe_count(field(v, "memory_bytes", p), at(p, "memory_bytes"), 1);
    m.cache_bytes = maybe_count(field(v, "cache_bytes", p), at(p, "cache_bytes"));
    auto net = field(v, "network", p); object(net, at(p, "network"), {"bandwidth_mbps", "rtt_ms"});
    m.bandwidth_mbps = maybe_number(field(net, "bandwidth_mbps", at(p, "network")), at(p, "network/bandwidth_mbps"), 0, true);
    m.rtt_ms = maybe_number(field(net, "rtt_ms", at(p, "network")), at(p, "network/rtt_ms"));
    auto reserved = field(v, "reserved_resources", p); object(reserved, at(p, "reserved_resources"), {"cpu_cores", "memory_bytes"});
    m.reserved_cpu_cores = maybe_number(field(reserved, "cpu_cores", at(p, "reserved_resources")), at(p, "reserved_resources/cpu_cores"));
    m.reserved_memory_bytes = maybe_count(field(reserved, "memory_bytes", at(p, "reserved_resources")), at(p, "reserved_resources/memory_bytes"));
    if (m.cpu_cores && m.reserved_cpu_cores) require(*m.reserved_cpu_cores <= static_cast<double>(*m.cpu_cores), p, "reserved CPU exceeds total");
    if (m.memory_bytes && m.reserved_memory_bytes) require(*m.reserved_memory_bytes <= *m.memory_bytes, p, "reserved RAM exceeds total");
    m.fixed_roles = roles(field(v, "fixed_roles", p), at(p, "fixed_roles"), BASE);
    m.allowed_roles = roles(field(v, "allowed_roles", p), at(p, "allowed_roles"), EXEC);
    control_count += includes(m.fixed_roles, "control"); data_count += includes(m.fixed_roles, "data");
    input.machines.push_back(std::move(m));
  }
  require(control_count == 1 && data_count == 1, "/machines", "control and data each need exactly one fixed position");
  auto problems = array(field(root, "problems", ""), "/problems", 1, 100000); ids.clear();
  for (size_t i = 0; i < problems.size(); ++i) {
    auto v = problems[i]; auto p = "/problems/" + std::to_string(i);
    object(v, p, {"problem_id", "judge_mode", "test_case_count", "expected_submissions", "size_parameters", "input_bytes_per_case", "output_bytes_per_case", "time_complexity", "space_complexity", "limits", "costs", "artifacts"});
    Problem q;
    q.id = identifier(field(v, "problem_id", p), at(p, "problem_id")); require(ids.insert(q.id).second, p, "duplicate problem_id");
    q.judge_mode = choice(field(v, "judge_mode", p), at(p, "judge_mode"), {"normal", "special"});
    q.test_case_count = maybe_count(field(v, "test_case_count", p), at(p, "test_case_count"), 1);
    q.expected_submissions = maybe_count(field(v, "expected_submissions", p), at(p, "expected_submissions"));
    q.input_bytes_per_case = maybe_count(field(v, "input_bytes_per_case", p), at(p, "input_bytes_per_case"));
    q.output_bytes_per_case = maybe_count(field(v, "output_bytes_per_case", p), at(p, "output_bytes_per_case"));
    auto sizes = field(v, "size_parameters", p); require(sizes && json_object_is_type(sizes, json_type_object), at(p, "size_parameters"), "expected object");
    json_object_object_foreach(sizes, key, val) {
      require(valid_size_key(key), at(p, "size_parameters"), "invalid size parameter");
      q.size_parameters[key] = maybe_number(val, at(p, "size_parameters/" + std::string(key)));
    }
    q.time_complexity = maybe_text(field(v, "time_complexity", p), at(p, "time_complexity"));
    q.space_complexity = maybe_text(field(v, "space_complexity", p), at(p, "space_complexity"));
    auto lim = field(v, "limits", p); object(lim, at(p, "limits"), {"time_ms", "memory_bytes"});
    q.time_limit_ms = maybe_number(field(lim, "time_ms", at(p, "limits")), at(p, "limits/time_ms"), 0, true);
    q.memory_limit_bytes = maybe_count(field(lim, "memory_bytes", at(p, "limits")), at(p, "limits/memory_bytes"), 1);
    auto costs = field(v, "costs", p); object(costs, at(p, "costs"), {"compile", "eval", "special"});
    q.compile = cost(field(costs, "compile", at(p, "costs")), at(p, "costs/compile"));
    q.eval = cost(field(costs, "eval", at(p, "costs")), at(p, "costs/eval"));
    auto spec = field(costs, "special", at(p, "costs"));
    if (spec) q.special = cost(spec, at(p, "costs/special"));
    require((q.judge_mode == "special") == q.special.has_value(), at(p, "costs/special"), "normal uses null, special requires a cost object");
    J artifacts = nullptr;
    if (json_object_object_get_ex(v, "artifacts", &artifacts) && artifacts) {
      auto ap = at(p, "artifacts"); object(artifacts, ap, {"source_bytes", "binary_bytes", "answer_bytes_per_case", "checker_bytes", "source"});
      q.artifacts = Artifacts{
        maybe_count(field(artifacts, "source_bytes", ap), at(ap, "source_bytes"), 1),
        maybe_count(field(artifacts, "binary_bytes", ap), at(ap, "binary_bytes"), 1),
        maybe_count(field(artifacts, "answer_bytes_per_case", ap), at(ap, "answer_bytes_per_case")),
        maybe_count(field(artifacts, "checker_bytes", ap), at(ap, "checker_bytes"), 1),
        text(field(artifacts, "source", ap), at(ap, "source"), 180)};
      require(q.judge_mode == "special" || !q.artifacts->checker_bytes, at(ap, "checker_bytes"), "normal problems use null checker size");
    }
    input.problems.push_back(std::move(q));
  }
  auto w = field(root, "workload", ""); object(w, "/workload", {"problem_count", "arrival_pattern", "window_ms", "cache_state"});
  input.problem_count = maybe_count(field(w, "problem_count", "/workload"), "/workload/problem_count", 1);
  if (input.problem_count) require(*input.problem_count >= static_cast<int64_t>(input.problems.size()), "/workload/problem_count", "fewer than supplied problem profiles");
  input.arrival_pattern = choice(field(w, "arrival_pattern", "/workload"), "/workload/arrival_pattern", {"batch", "uniform", "unknown"});
  input.window_ms = maybe_number(field(w, "window_ms", "/workload"), "/workload/window_ms", 0, true);
  require(input.arrival_pattern != "batch" || !input.window_ms, "/workload/window_ms", "batch requires null (not applicable)");
  input.cache_state = choice(field(w, "cache_state", "/workload"), "/workload/cache_state", {"cold", "unknown"});
  return input;
}

Inspection inspect(const Input& input) {
  Inspection r;
  r.demands = {{"compile"}, {"eval"}, {"special"}};
  for (size_t i = 0; i < input.machines.size(); ++i) {
    const auto& m = input.machines[i]; auto p = "/machines/" + std::to_string(i);
    Resources b; b.machine_id = m.id; b.bandwidth_mbps = m.bandwidth_mbps; b.effective_cache_bytes = m.cache_bytes;
    if (!m.cpu_cores) missing(r, at(p, "cpu_cores"), "machine CPU capacity is unknown");
    if (!m.memory_bytes) missing(r, at(p, "memory_bytes"), "machine RAM capacity is unknown");
    if (!m.reserved_cpu_cores) missing(r, at(p, "reserved_resources/cpu_cores"), "CPU reservation is unknown");
    if (!m.reserved_memory_bytes) missing(r, at(p, "reserved_resources/memory_bytes"), "RAM reservation is unknown");
    if (m.cpu_cores && m.reserved_cpu_cores) b.available_cpu_cores = static_cast<double>(*m.cpu_cores) - *m.reserved_cpu_cores;
    if (m.memory_bytes && m.reserved_memory_bytes) b.available_memory_bytes = *m.memory_bytes - *m.reserved_memory_bytes;
    if (!m.cache_bytes) {
      b.effective_cache_bytes = 0;
      r.assumptions.push_back({at(p, "cache_bytes"), "unknown disk-cache capacity: reserve no cache in this model", "0"});
    }
    r.resources.push_back(b);
  }
  if (!input.problem_count) missing(r, "/workload/problem_count", "total problem count is unknown");
  else if (*input.problem_count > static_cast<int64_t>(input.problems.size())) missing(r, "/problems", "some problem profiles are absent");
  if (input.arrival_pattern == "unknown") missing(r, "/workload/arrival_pattern", "arrival scenario is unknown");
  if (input.arrival_pattern == "uniform" && !input.window_ms) missing(r, "/workload/window_ms", "uniform arrivals need a window");
  if (input.cache_state == "unknown") r.assumptions.push_back({"/workload/cache_state", "evaluate an explicit cold application-cache scenario", "\"cold\""});
  bool active = false;
  for (size_t i = 0; i < input.problems.size(); ++i) {
    const auto& q = input.problems[i]; auto p = "/problems/" + std::to_string(i);
    ProblemWorkload w; w.problem_id = q.id; w.submissions = q.expected_submissions;
    bool needed = !q.expected_submissions || *q.expected_submissions > 0;
    active = active || needed;
    if (q.expected_submissions && *q.expected_submissions == 0) {
      w.test_runs = 0; w.logical_io_bytes = 0; r.workloads.push_back(w); continue;
    }
    if (!q.expected_submissions) missing(r, at(p, "expected_submissions"), "submission volume is unknown");
    if (!q.test_case_count) missing(r, at(p, "test_case_count"), "test count is unknown");
    if (!q.time_limit_ms) missing(r, at(p, "limits/time_ms"), "needed to align control's dispatch estimate; not used as actual CPU cost");
    if (!q.input_bytes_per_case) missing(r, at(p, "input_bytes_per_case"), "input volume is unknown");
    if (!q.output_bytes_per_case) missing(r, at(p, "output_bytes_per_case"), "output volume is unknown");
    if (q.expected_submissions && q.test_case_count) w.test_runs = times(*q.expected_submissions, *q.test_case_count, p);
    if (w.test_runs && q.input_bytes_per_case && q.output_bytes_per_case)
      w.logical_io_bytes = times(*w.test_runs, plus(*q.input_bytes_per_case, *q.output_bytes_per_case, p), p);
    r.workloads.push_back(w);
    for (size_t j = 0; j < r.demands.size(); ++j) {
      if (j == 2 && q.judge_mode != "special") continue;
      auto& d = r.demands[j];
      // An unknown submission count may be zero. Keep its workload unknown,
      // but do not use a potential role to prove the whole input infeasible.
      if (q.expected_submissions && !includes(r.required_roles, d.role)) r.required_roles.push_back(d.role);
      const auto& c = j == 0 ? q.compile : j == 1 ? q.eval : *q.special;
      Count operations = j == 0 ? q.expected_submissions : w.test_runs;
      add(d.operations, operations, at(p, "costs/" + d.role));
      auto cp = at(p, "costs/" + d.role);
      Measure cpu = c.cpu_ms;
      if (!cpu) missing(r, at(cp, "cpu_ms"), "need a calibrated/estimated CPU cost; complexity or time limit alone is not milliseconds");
      else if (*cpu == 0) {
        cpu = 1;
        r.assumptions.push_back({at(cp, "cpu_ms"), "recorded zero-ms cost normalized to one reference-core ms for modelling", "1"});
      }
      Measure work;
      if (operations && cpu) {
        double value = static_cast<double>(*operations) * *cpu;
        require(std::isfinite(value), cp, "CPU work estimate overflows"); work = value;
      }
      add(d.reference_cpu_work_ms, work, cp);
      if (!c.memory_bytes) { missing(r, at(cp, "memory_bytes"), "peak memory estimate is unknown"); d.peak_memory_per_slot.reset(); }
      else if (d.peak_memory_per_slot) d.peak_memory_per_slot = std::max(*d.peak_memory_per_slot, *c.memory_bytes);
    }
  }
  if (active && !input.reference_cpu) missing(r, "/reference_cpu", "CPU costs and relative speed need the same reference");
  for (size_t i = 0; i < input.machines.size() && active; ++i) {
    const auto& m = input.machines[i]; auto p = "/machines/" + std::to_string(i);
    if (!m.allowed_roles.empty() && !m.cpu_score) missing(r, at(p, "cpu_score"), "execution speed is unknown");
    if (!m.allowed_roles.empty() || includes(m.fixed_roles, "data")) {
      if (!m.bandwidth_mbps) missing(r, at(p, "network/bandwidth_mbps"), "shared effective bandwidth is unknown");
      if (!m.allowed_roles.empty() && !m.rtt_ms) missing(r, at(p, "network/rtt_ms"), "RTT to data is unknown");
    }
  }
  for (const auto& role : r.required_roles) {
    bool any = false, unresolved = false;
    const auto& demand = *std::find_if(r.demands.begin(), r.demands.end(), [&](const auto& d) { return d.role == role; });
    for (size_t i = 0; i < input.machines.size(); ++i) {
      if (!includes(input.machines[i].allowed_roles, role)) continue;
      const auto& b = r.resources[i];
      if (!b.available_cpu_cores || !b.available_memory_bytes || !demand.peak_memory_per_slot) { unresolved = true; continue; }
      any = any || (*b.available_cpu_cores > 0 && *b.available_memory_bytes >= *demand.peak_memory_per_slot);
    }
    if (!any && !unresolved) impossible(r, "no machine can host required role " + role + " with one slot");
  }
  r.diagnostics.push_back("P2 model inspection only: no role optimization, makespan prediction, task assignment or deployment.");
  r.diagnostics.push_back("logical_io_bytes counts problem input plus output only; it is not total S3/download traffic (source/bin/checker excluded).");
  return r;
}

Candidate read_candidate(const std::string& path) {
  auto doc = load(path); auto v = doc.get();
  object(v, "", {"kind", "version", "example_only", "input_sha256", "algorithm", "variant", "seed", "iterations", "runtime_policy", "status", "machines", "estimated_metrics", "assumptions", "missing_fields", "diagnostics"});
  require(text(field(v, "kind", ""), "/kind") == "role_deployment_plan", "/kind", "not a role deployment candidate");
  require(count(field(v, "version", ""), "/version") == 2, "/version", "expected version 2");
  Candidate c;
  c.example_only = boolean(field(v, "example_only", ""), "/example_only");
  c.input_sha256 = text(field(v, "input_sha256", ""), "/input_sha256");
  require(algoos::protocol::valid_hash(c.input_sha256), "/input_sha256", "invalid SHA-256");
  c.algorithm = choice(field(v, "algorithm", ""), "/algorithm", {"greedy", "anneal"});
  c.variant = text(field(v, "variant", ""), "/variant", 64);
  auto seed = count(field(v, "seed", ""), "/seed"); require(seed <= 4294967295LL, "/seed", "seed outside uint32 range"); c.seed = static_cast<uint32_t>(seed);
  c.iterations = count(field(v, "iterations", ""), "/iterations");
  c.runtime_policy = choice(field(v, "runtime_policy", ""), "/runtime_policy", {"cache_aware"});
  c.status = choice(field(v, "status", ""), "/status", {"draft", "ready", "needs_information", "infeasible"});
  auto ms = array(field(v, "machines", ""), "/machines", 0, 4096);
  for (size_t i = 0; i < ms.size(); ++i) {
    auto p = "/machines/" + std::to_string(i); auto m = ms[i]; object(m, p, {"machine_id", "fixed_roles", "allocations"});
    MachinePlan mp; mp.machine_id = identifier(field(m, "machine_id", p), at(p, "machine_id"));
    mp.fixed_roles = roles(field(m, "fixed_roles", p), at(p, "fixed_roles"), BASE);
    auto allocations = array(field(m, "allocations", p), at(p, "allocations"));
    for (size_t j = 0; j < allocations.size(); ++j) {
      auto a = allocations[j]; auto ap = at(p, "allocations/" + std::to_string(j));
      object(a, ap, {"role", "node_id", "cpu_cores", "memory_bytes", "slots", "cache_bytes"});
      Allocation x{choice(field(a, "role", ap), at(ap, "role"), EXEC), identifier(field(a, "node_id", ap), at(ap, "node_id")),
        number(field(a, "cpu_cores", ap), at(ap, "cpu_cores"), 0, true), count(field(a, "memory_bytes", ap), at(ap, "memory_bytes"), 1),
        count(field(a, "slots", ap), at(ap, "slots"), 1), count(field(a, "cache_bytes", ap), at(ap, "cache_bytes"))};
      require(x.slots <= 1024 && x.node_id.starts_with(x.role + "-"), ap, "invalid slots or role/node prefix");
      mp.allocations.push_back(x);
    }
    c.machines.push_back(std::move(mp));
  }
  auto metrics = field(v, "estimated_metrics", "");
  c.has_estimated_metrics = metrics != nullptr;
  if (metrics) {
    object(metrics, "/estimated_metrics", {"estimated_makespan_ms", "estimated_download_bytes"});
    (void)number(field(metrics, "estimated_makespan_ms", "/estimated_metrics"), "/estimated_metrics/estimated_makespan_ms");
    (void)number(field(metrics, "estimated_download_bytes", "/estimated_metrics"), "/estimated_metrics/estimated_download_bytes");
  }
  for (auto a : array(field(v, "assumptions", ""), "/assumptions")) {
    object(a, "/assumptions", {"path", "basis", "value"});
    require(text(field(a, "path", "/assumptions"), "/assumptions/path").starts_with('/'), "/assumptions/path", "expected input path");
    (void)text(field(a, "basis", "/assumptions"), "/assumptions/basis", 1000000); (void)field(a, "value", "/assumptions");
  }
  for (auto a : array(field(v, "missing_fields", ""), "/missing_fields")) {
    object(a, "/missing_fields", {"path", "reason"});
    auto path_value = text(field(a, "path", "/missing_fields"), "/missing_fields/path");
    require(path_value.starts_with('/'), "/missing_fields/path", "expected input path");
    c.missing_fields.emplace_back(path_value, text(field(a, "reason", "/missing_fields"), "/missing_fields/reason", 1000000));
  }
  for (auto a : array(field(v, "diagnostics", ""), "/diagnostics")) c.diagnostics.push_back(text(a, "/diagnostics", 1000000));
  if (c.status == "ready") require(!c.example_only && metrics && !c.machines.empty() && c.missing_fields.empty(), "/status", "ready requires non-example, metrics, machines and no missing fields");
  if (c.status == "needs_information") require(!c.missing_fields.empty(), "/missing_fields", "needs_information requires missing fields");
  if (c.status == "infeasible") require(!c.diagnostics.empty(), "/diagnostics", "infeasible requires diagnostics");
  return c;
}

Inspection inspect_candidate(const Input& input, const Candidate& candidate) {
  require(candidate.status == "draft" || candidate.status == "ready" || candidate.status == "needs_information" || candidate.status == "infeasible", "/status", "unsupported candidate status");
  if (candidate.status == "ready") require(!candidate.example_only && candidate.has_estimated_metrics && !candidate.machines.empty() && candidate.missing_fields.empty(), "/status", "ready requires complete non-example metadata");
  require(candidate.input_sha256 == input.input_sha256, "/input_sha256", "candidate does not match raw input bytes");
  require(candidate.runtime_policy == input.runtime_policy, "/runtime_policy", "candidate policy differs from input");
  auto r = inspect(input);
  std::map<std::string, size_t> index;
  for (size_t i = 0; i < input.machines.size(); ++i) index.emplace(input.machines[i].id, i);
  std::set<std::string> seen_machines, seen_nodes, covered;
  for (const auto& mp : candidate.machines) {
    require(index.contains(mp.machine_id) && seen_machines.insert(mp.machine_id).second, "/machines", "unknown or repeated machine in candidate");
    auto i = index.at(mp.machine_id); const auto& m = input.machines[i]; const auto& b = r.resources[i];
    auto fixed = mp.fixed_roles; auto original = m.fixed_roles; std::sort(fixed.begin(), fixed.end()); std::sort(original.begin(), original.end());
    require(fixed == original, "/machines/" + mp.machine_id, "fixed control/data roles changed");
    double cpu = 0; int64_t ram = 0, cache = 0;
    for (const auto& a : mp.allocations) {
      require(std::isfinite(a.cpu_cores) && a.cpu_cores > 0 && a.memory_bytes > 0 && a.cache_bytes >= 0 && a.slots >= 1 && a.slots <= 1024, "/machines/" + mp.machine_id, "invalid allocation resource values");
      require(valid_id(a.node_id) && a.node_id.starts_with(a.role + "-"), "/machines/" + mp.machine_id, "invalid node_id or role prefix");
      require(EXEC.contains(a.role) && includes(m.allowed_roles, a.role), "/machines/" + mp.machine_id, "execution role not allowed");
      require(seen_nodes.insert(a.node_id).second, "/machines", "node_id must be globally unique"); covered.insert(a.role);
      cpu += a.cpu_cores; require(std::isfinite(cpu), "/machines", "CPU budget sum overflows");
      ram = plus(ram, a.memory_bytes, "/machines"); cache = plus(cache, a.cache_bytes, "/machines");
      const auto& d = *std::find_if(r.demands.begin(), r.demands.end(), [&](const auto& x) { return x.role == a.role; });
      if (d.peak_memory_per_slot && a.memory_bytes / a.slots < *d.peak_memory_per_slot)
        impossible(r, a.node_id + ": RAM budget per slot is below workload peak");
    }
    if (b.available_cpu_cores && cpu > *b.available_cpu_cores + 1e-9) impossible(r, m.id + ": co-located CPU budgets exceed machine capacity after reservation");
    if (b.available_memory_bytes && ram > *b.available_memory_bytes) impossible(r, m.id + ": co-located RAM budgets exceed machine capacity after reservation");
    if (m.cache_bytes && cache > *m.cache_bytes) impossible(r, m.id + ": combined disk cache exceeds available capacity");
    if (!m.cache_bytes && cache > 0) missing(r, "/machines/" + std::to_string(i) + "/cache_bytes", "candidate requests disk cache but physical cache capacity is unknown");
  }
  if (candidate.status == "ready" || candidate.status == "draft") {
    require(seen_machines.size() == input.machines.size(), "/machines", "candidate must retain all input machines, including fixed infrastructure");
    for (const auto& role : r.required_roles) if (!covered.contains(role)) impossible(r, "candidate omits required role " + role);
  }
  for (const auto& [path, reason] : candidate.missing_fields) missing(r, path, reason);
  if (candidate.status == "infeasible") impossible(r, "candidate declares infeasible");
  r.candidate_status = candidate.example_only ? "reference_only" : "resource_checks_only";
  r.diagnostics.push_back("Candidate resource checks do not verify prediction accuracy and never deploy services.");
  return r;
}

NetworkCalendar::NetworkCalendar(const Input& input) {
  for (const auto& m : input.machines) {
    machines_.emplace(m.id, m); free_at_[m.id] = 0;
    if (includes(m.fixed_roles, "data")) { require(data_machine_.empty(), "/machines", "multiple data machines"); data_machine_ = m.id; }
  }
  require(!data_machine_.empty(), "/machines", "fixed data machine is absent");
}
Transfer NetworkCalendar::reserve(const std::string& id, int64_t bytes, double earliest) {
  require(machines_.contains(id), "/network", "unknown machine_id");
  require(bytes >= 0 && std::isfinite(earliest) && earliest >= 0, "/network", "invalid transfer size or time");
  if (bytes == 0 || id == data_machine_) return {earliest, earliest, {}};
  const auto& m = machines_.at(id); const auto& data = machines_.at(data_machine_);
  require(m.bandwidth_mbps && data.bandwidth_mbps && m.rtt_ms, "/network", "bandwidth or RTT missing; cannot assume a free transfer");
  auto rate = std::min(*m.bandwidth_mbps, *data.bandwidth_mbps);
  require(std::isfinite(rate) && rate > 0 && std::isfinite(*m.rtt_ms) && *m.rtt_ms >= 0, "/network", "invalid shared-link measurements");
  double start = std::max({earliest, free_at_.at(id), free_at_.at(data_machine_)});
  double finish = start + static_cast<double>(bytes) * 0.008 / rate + *m.rtt_ms;
  require(std::isfinite(finish), "/network", "transfer cost overflows");
  free_at_[id] = finish; free_at_[data_machine_] = finish;
  return {start, finish, id == data_machine_ ? std::vector<std::string>{id} : std::vector<std::string>{id, data_machine_}};
}

std::string to_json(const Input& input, const Inspection& r) {
  auto out = Json::object(); out.add_string("kind", "role_model_inspection"); out.add_int("version", 2);
  out.add_string("status", r.status); out.add_string("input_sha256", input.input_sha256);
  out.add_string("runtime_policy", input.runtime_policy); out.add_bool("deployment_ready", false);
  out.add_string("candidate_status", r.candidate_status); out.add("required_roles", strings(r.required_roles));
  auto missing_json = Json::array();
  for (const auto& m : r.missing_fields) { auto j = Json::object(); j.add_string("path", m.path); j.add_string("reason", m.reason); json_object_array_add(missing_json.get(), j.release()); }
  out.add("missing_fields", std::move(missing_json));
  auto assumptions = Json::array();
  for (const auto& a : r.assumptions) { auto j = Json::object(); j.add_string("path", a.path); j.add_string("basis", a.basis); j.add("value", Json::parse(a.value_json)); json_object_array_add(assumptions.get(), j.release()); }
  out.add("assumptions", std::move(assumptions)); out.add("diagnostics", strings(r.diagnostics));
  auto budgets = Json::array();
  for (const auto& b : r.resources) { auto j = Json::object(); j.add_string("machine_id", b.machine_id); optional(j, "available_cpu_cores", b.available_cpu_cores); optional(j, "available_memory_bytes", b.available_memory_bytes); optional(j, "effective_cache_bytes", b.effective_cache_bytes); optional(j, "shared_bandwidth_mbps", b.bandwidth_mbps); json_object_array_add(budgets.get(), j.release()); }
  out.add("machine_resources", std::move(budgets));
  auto demands = Json::array();
  for (const auto& d : r.demands) { auto j = Json::object(); j.add_string("role", d.role); optional(j, "operations", d.operations); optional(j, "reference_cpu_work_ms", d.reference_cpu_work_ms); optional(j, "peak_memory_per_slot", d.peak_memory_per_slot); json_object_array_add(demands.get(), j.release()); }
  out.add("role_workloads", std::move(demands));
  auto workloads = Json::array();
  for (const auto& w : r.workloads) { auto j = Json::object(); j.add_string("problem_id", w.problem_id); optional(j, "submissions", w.submissions); optional(j, "test_runs", w.test_runs); optional(j, "logical_io_bytes", w.logical_io_bytes); json_object_array_add(workloads.get(), j.release()); }
  out.add("problem_workloads", std::move(workloads));
  return out.dump();
}

int inspect_cli(int argc, char** argv) {
  try {
    std::string path, candidate;
    for (int i = 2; i < argc; ++i) {
      std::string key = argv[i]; require(key == "--input" || key == "--plan", "/cli", "inspect accepts --input and optional --plan only");
      require(i + 1 < argc, "/cli", "option value is absent");
      auto& target = key == "--input" ? path : candidate; require(target.empty(), "/cli", "duplicate option"); target = argv[++i];
    }
    require(!path.empty(), "/cli", "usage: algoos-plan inspect --input role_input.json [--plan candidate.json]");
    auto input = read_input(path); auto result = candidate.empty() ? inspect(input) : inspect_candidate(input, read_candidate(candidate));
    std::cout << to_json(input, result) << '\n';
    return result.status == "model_ready" ? 0 : result.status == "needs_information" ? 2 : 1;
  } catch (const std::exception& e) {
    auto j = Json::object(); j.add_string("kind", "role_model_inspection"); j.add_int("version", 2); j.add_string("status", "invalid_input"); j.add_bool("deployment_ready", false); j.add_string("error", e.what()); std::cout << j.dump() << '\n'; return 1;
  }
}
}  // namespace algoos::planning::roles
