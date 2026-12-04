#pragma once
#include <cstddef>
#include <map>
#include <string>
#include <vector>

namespace algoos::planning {
/// An immutable object whose transfer and local cache space are modelled.
struct Object { std::string hash; double bytes; };
/// One virtual machine. memory_bytes is the total memory reserved for its slots.
struct Machine {
  std::string name, role{"eval"};
  size_t slots{1};
  double speed{1}, mbps{1000}, rtt_ms{0}, memory_bytes{1e18}, cache_bytes{0};
  std::vector<Object> cached;
  std::vector<std::string> allowed_roles;
};
/// A task in a known batch. Dependencies refer to unique task IDs.
struct Task {
  std::string id, problem, test, role{"eval"}, source_hash;
  double cpu_ms{0}, memory_bytes{0}, arrival_ms{0};
  std::vector<Object> objects;
  std::vector<std::string> dependencies;
};
struct Input {
  std::vector<Machine> machines;
  std::vector<Task> tasks;
  std::string snapshot_json;
};
/// Check role and the per-slot memory reservation for a task.
bool compatible(const Machine& machine, const Task& task);
/// Read the richer JSON format from a file and validate its complete task graph.
Input read_json(const std::string& path);
/// Read the original interactive format for eval-only batches.
Input read_interactive();
/// Validate capacities and IDs, then topologically order tasks with a longest-job tie break.
void validate_and_order(Input& input);
}
