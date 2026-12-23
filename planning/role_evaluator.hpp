#pragma once
#include "role_model.hpp"
#include <cstddef>

namespace algoos::planning::roles {

// Snapshot scoring mirrors algoos_algorithms.policies.assign(cache_aware).
// CPU cost profiles belong to simulation, never to this dispatch estimate.
struct ReadyEval {
  size_t key;
  int64_t enqueue_seq, sequence;
  double estimate_ms;
  std::string bin_id, bundle_id;
};
struct EvalNode {
  size_t key;
  std::string node_id;
  int64_t slots, running;
  double load_score;
  std::vector<std::string> cached_ids;
};
struct EvalChoice { size_t job, node; double score, estimate_ms; bool cache_hit; };
std::optional<EvalChoice> choose_eval(const std::vector<ReadyEval>& cases, const std::vector<EvalNode>& nodes);

struct RoleMetrics {
  std::string role;
  int64_t operations{0}, download_bytes{0}, upload_bytes{0}, cache_hits{0}, cache_misses{0};
  double cpu_work_ms{0};
};
struct JobTrace {
  size_t id;
  std::string role, problem_id, node_id, machine_id;
  int64_t submission, sequence;
  std::optional<size_t> dependency;
  double ready_ms, dispatch_ms, cpu_start_ms, cpu_finish_ms, finish_ms;
};
struct TransferTrace {
  size_t job;
  std::string machine_id, direction, object_id;
  int64_t bytes;
  double start_ms, finish_ms;
};
struct Evaluation {
  Inspection inspection;
  std::string status;
  std::string input_sha256;
  std::string configuration_sha256, configuration_json;
  std::optional<double> makespan_ms;
  int64_t download_bytes{0}, upload_bytes{0}, local_object_bytes{0};
  std::vector<RoleMetrics> roles;
  std::vector<JobTrace> jobs;
  std::vector<TransferTrace> transfers;
};
struct EvaluationOptions {
  bool trace{false};
  size_t max_operations{20000};
  size_t max_dispatch_comparisons{5000000};
};
// A pure offline evaluation of a GIVEN role candidate. No role/placement search.
Inspection inspect_evaluation_input(const Input& input);
Evaluation evaluate(const Input& input, const Candidate& candidate, EvaluationOptions options = {});
std::string evaluation_json(const Evaluation& result, bool trace = false);
int evaluate_cli(int argc, char** argv);

}  // namespace algoos::planning::roles
