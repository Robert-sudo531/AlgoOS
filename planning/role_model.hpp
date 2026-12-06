#pragma once

#include <cstdint>
#include <map>
#include <optional>
#include <stdexcept>
#include <string>
#include <vector>

namespace algoos::planning::roles {

struct InputError : std::runtime_error { using std::runtime_error::runtime_error; };
using Count = std::optional<int64_t>;
using Measure = std::optional<double>;

/// One shared CPU/RAM/cache/NIC boundary, independent of Worker identities.
struct Machine {
  std::string id;
  Count cpu_cores, memory_bytes, cache_bytes, reserved_memory_bytes;
  Measure cpu_score, bandwidth_mbps, rtt_ms, reserved_cpu_cores;
  std::vector<std::string> fixed_roles, allowed_roles;
};
struct Cost {
  Measure cpu_ms;
  Count memory_bytes;
  std::string source;
};
struct Artifacts {
  Count source_bytes, binary_bytes, answer_bytes_per_case, checker_bytes;
  std::string source;
};
struct Problem {
  std::string id, judge_mode;
  Count test_case_count, expected_submissions, input_bytes_per_case, output_bytes_per_case;
  std::map<std::string, Measure> size_parameters;
  std::optional<std::string> time_complexity, space_complexity;
  Measure time_limit_ms;
  Count memory_limit_bytes;
  Cost compile, eval;
  std::optional<Cost> special;
  std::optional<Artifacts> artifacts;
};
struct Input {
  std::string description, runtime_policy, input_sha256;
  std::optional<std::string> reference_cpu;
  std::vector<Machine> machines;
  std::vector<Problem> problems;
  Count problem_count;
  std::string arrival_pattern, cache_state;
  Measure window_ms;
};
struct Allocation {
  std::string role, node_id;
  double cpu_cores;
  int64_t memory_bytes, slots, cache_bytes;
};
struct MachinePlan {
  std::string machine_id;
  std::vector<std::string> fixed_roles;
  std::vector<Allocation> allocations;
};
/// A candidate is data to validate, not a task-placement table or deployed state.
struct Candidate {
  std::string input_sha256, algorithm, variant, runtime_policy, status;
  bool example_only{false};
  bool has_estimated_metrics{false};
  uint32_t seed{0};
  int64_t iterations{0};
  std::vector<MachinePlan> machines;
  std::vector<std::pair<std::string, std::string>> missing_fields;
  std::vector<std::string> diagnostics;
};
struct MissingField { std::string path, reason; };
struct Assumption { std::string path, basis, value_json; };
struct Resources {
  std::string machine_id;
  Measure available_cpu_cores, bandwidth_mbps;
  Count available_memory_bytes, effective_cache_bytes;
};
struct Demand {
  std::string role;
  Count operations{0}, peak_memory_per_slot{0};
  Measure reference_cpu_work_ms{0};
};
struct ProblemWorkload {
  std::string problem_id;
  Count submissions, test_runs, logical_io_bytes;
};
struct Inspection {
  /// model_ready only means the P2 model can feed P3, never a deployable plan.
  std::string status{"model_ready"}, candidate_status{"not_provided"};
  std::vector<MissingField> missing_fields;
  std::vector<Assumption> assumptions;
  std::vector<std::string> diagnostics;
  std::vector<Resources> resources;
  std::vector<Demand> demands;
  std::vector<ProblemWorkload> workloads;
  std::vector<std::string> required_roles;
};

Input read_input(const std::string& path);
Candidate read_candidate(const std::string& path);
Inspection inspect(const Input& input);
Inspection inspect_candidate(const Input& input, const Candidate& candidate);
std::string to_json(const Input& input, const Inspection& result);

/// Conservative serialized transfers share both the machine and data NIC calendars.
/// Use machine_id, not node_id: co-located roles cannot obtain independent links.
struct Transfer { double start_ms, finish_ms; std::vector<std::string> shared_links; };
class NetworkCalendar {
 public:
  explicit NetworkCalendar(const Input& input);
  Transfer reserve(const std::string& machine_id, int64_t bytes, double earliest_ms);
 private:
  std::map<std::string, Machine> machines_;
  std::map<std::string, double> free_at_;
  std::string data_machine_;
};

int inspect_cli(int argc, char** argv);
}  // namespace algoos::planning::roles
