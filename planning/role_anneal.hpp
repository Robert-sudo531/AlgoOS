#pragma once
#include "role_greedy.hpp"

namespace algoos::planning::roles {
struct AnnealOptions {
  uint32_t seed{7};
  size_t iterations{200};
  double temperature_fraction{0.1}, cooling_ratio{0.001};
  bool trace{false};
  GreedyOptions greedy;
};
struct RoleProposal {
  std::string kind, detail, reason;
  std::optional<Candidate> candidate;
};
// A single bounded neighborhood proposal, also exposed for independent tests.
RoleProposal propose_role_neighbor(const Input& input, const Candidate& current,
                                  const std::string& kind, uint32_t seed);
bool anneal_accept(double current_ms, double proposal_ms, double temperature_ms, double draw);
struct AnnealStep {
  size_t step, generation_attempts;
  std::string kind, detail, status, configuration_sha256;
  double temperature_ms, current_ms, best_ms;
  std::optional<double> proposal_ms, acceptance_draw;
  bool accepted{false}, improved_best{false};
};
struct AnnealResult {
  AnnealOptions options;
  GreedyResult greedy;
  Candidate candidate;
  std::optional<Evaluation> evaluation;
  std::string status, stop_reason, search_sha256;
  size_t iterations{0}, proposal_attempts{0}, rejected_generation{0}, evaluations{0};
  size_t accepted{0}, accepted_worse{0}, model_rejections{0}, unique_configurations{0};
  double initial_temperature_ms{0};
  std::vector<AnnealStep> steps;
};
AnnealResult solve_roles_anneal(const Input& input, AnnealOptions options = {});
std::string anneal_plan_json(const AnnealResult& result);
std::string anneal_report_json(const AnnealResult& result);
int roles_anneal_cli(int argc, char** argv);
}  // namespace algoos::planning::roles
