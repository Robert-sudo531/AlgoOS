#pragma once
#include "model.hpp"
#include <cstdint>

namespace algoos::planning {
/// Node indices are stable references into Input::machines.
using Plan = std::vector<size_t>;
struct Timing {
  double start_ms, finish_ms, download_bytes;
};
struct Simulation {
  double makespan_ms{0}, download_bytes{0};
  std::vector<Timing> tasks;
};
/// Simulate fixed assignments, slots, per-node download contention and LRU caches.
Simulation simulate(const Input& input, Plan& plan, bool greedy);
/// Enumerate up to 4096 allowed pool configurations and retain the best greedy configuration.
void choose_pool_roles(Input& input);
/// Use greedy construction, optionally followed by reproducible simulated annealing.
Plan solve(const Input& input, bool anneal, uint32_t seed, size_t iterations);
}
