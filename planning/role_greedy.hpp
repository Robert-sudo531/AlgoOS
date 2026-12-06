#pragma once
#include "role_evaluator.hpp"

namespace algoos::planning::roles {
struct GreedyOptions {
  std::string variant{"best"};
  size_t evaluations_per_variant{32};
  size_t construction_steps{4096};
  size_t refinement_rounds{4};
  EvaluationOptions evaluator;
};
struct GreedyTrial {
  std::string move, status, configuration_sha256;
  std::optional<double> makespan_ms;
};
struct GreedyVariant {
  std::string variant, status, stop_reason;
  size_t construction_steps{0}, evaluations{0}, refinement_rounds{0};
  Candidate candidate;
  std::optional<Evaluation> initial, best;
  std::vector<GreedyTrial> trials;
};
struct GreedyResult {
  std::string status;
  GreedyOptions options;
  Inspection inspection;
  Candidate candidate;
  std::optional<Evaluation> evaluation;
  std::vector<GreedyVariant> variants;
  size_t evaluations{0};
};
GreedyResult solve_roles_greedy(const Input& input, GreedyOptions options = {});
std::string greedy_plan_json(const GreedyResult& result);
std::string greedy_report_json(const GreedyResult& result);
int roles_greedy_cli(int argc, char** argv);
}  // namespace algoos::planning::roles
