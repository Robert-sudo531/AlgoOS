#include "role_evaluator.hpp"
#include "algoos/protocol/json.hpp"
#include "algoos/protocol/digest.hpp"

#include <algorithm>
#include <cmath>
#include <iostream>
#include <limits>
#include <map>
#include <numeric>
#include <set>
#include <tuple>

namespace algoos::planning::roles {
namespace {
using algoos::protocol::Json;
constexpr double INF = std::numeric_limits<double>::infinity();
constexpr double TRANSFER_PENALTY = 400.0;
constexpr double HEARTBEAT_LOAD = 1500.0;
const std::vector<std::string> ROLE_NAMES{"compile", "eval", "special"};
void ensure(bool ok, const std::string& message) { if (!ok) throw InputError(message); }
void sum_bytes(int64_t& total, int64_t n) {
  ensure(n >= 0 && total <= std::numeric_limits<int64_t>::max() - n, "byte total exceeds int64 range"); total += n;
}
void need(Inspection& r, std::string path, std::string reason) {
  if (std::none_of(r.missing_fields.begin(), r.missing_fields.end(), [&](const auto& x) { return x.path == path; }))
    r.missing_fields.push_back({std::move(path), std::move(reason)});
  if (r.status != "infeasible") r.status = "needs_information";
}
double service_cost(const Cost& c) { return c.cpu_ms.value() == 0 ? 1.0 : c.cpu_ms.value(); }
int role_index(const std::string& s) {
  return static_cast<int>(std::find(ROLE_NAMES.begin(), ROLE_NAMES.end(), s) - ROLE_NAMES.begin());
}
bool cached(const ReadyEval& c, const EvalNode& n) {
  return (!c.bin_id.empty() && std::find(n.cached_ids.begin(), n.cached_ids.end(), c.bin_id) != n.cached_ids.end()) ||
    (!c.bundle_id.empty() && std::find(n.cached_ids.begin(), n.cached_ids.end(), c.bundle_id) != n.cached_ids.end());
}
std::string configuration_json(const Candidate& candidate) {
  auto j = Json::object(); j.add_string("input_sha256", candidate.input_sha256); j.add_string("runtime_policy", candidate.runtime_policy);
  auto machines = candidate.machines;
  std::sort(machines.begin(), machines.end(), [](const auto& a, const auto& b) { return a.machine_id < b.machine_id; });
  auto array = Json::array();
  for (auto& m : machines) {
    auto x = Json::object(); x.add_string("machine_id", m.machine_id);
    std::sort(m.fixed_roles.begin(), m.fixed_roles.end()); auto fixed = Json::array();
    for (const auto& r : m.fixed_roles) json_object_array_add(fixed.get(), json_object_new_string(r.c_str()));
    x.add("fixed_roles", std::move(fixed));
    std::sort(m.allocations.begin(), m.allocations.end(), [](const auto& a, const auto& b) { return a.node_id < b.node_id; });
    auto allocations = Json::array();
    for (const auto& a : m.allocations) {
      auto v = Json::object(); v.add_string("role", a.role); v.add_string("node_id", a.node_id);
      v.add("cpu_cores", json_object_new_double(a.cpu_cores)); v.add_int("memory_bytes", a.memory_bytes); v.add_int("slots", a.slots); v.add_int("cache_bytes", a.cache_bytes);
      json_object_array_add(allocations.get(), v.release());
    }
    x.add("allocations", std::move(allocations)); json_object_array_add(array.get(), x.release());
  }
  j.add("machines", std::move(array)); return j.dump();
}
struct Object { std::string id; int64_t bytes; bool cacheable{true}; };
// Matches LocalCache's write-time eviction: reads do not refresh mtime.
struct Cache {
  explicit Cache(int64_t bytes) : capacity(bytes) {}
  int64_t capacity{0}, used{0};
  uint64_t clock{0};
  std::map<std::string, std::pair<int64_t, uint64_t>> entries;
  bool has(const std::string& id) const { return entries.contains(id); }
  void put(const Object& o) {
    if (!o.cacheable || o.bytes > capacity || o.bytes == 0) return;
    if (auto it = entries.find(o.id); it != entries.end()) {
      it->second.second = ++clock; return;
    }
    while (used > capacity - o.bytes && !entries.empty()) {
      auto oldest = std::min_element(entries.begin(), entries.end(), [](const auto& a, const auto& b) { return a.second.second < b.second.second; });
      used -= oldest->second.first; entries.erase(oldest);
    }
    used += o.bytes; entries.emplace(o.id, std::pair{o.bytes, ++clock});
  }
  std::vector<std::string> ids() const {
    std::vector<std::string> out; for (const auto& [id, item] : entries) { (void)item; out.push_back(id); } return out;
  }
};
enum class Phase { pending, ready, downloading, computing, uploading, done };
struct Job {
  size_t id, problem, submission;
  int64_t sequence;
  int role;
  std::optional<size_t> dependency;
  Phase phase{Phase::pending};
  std::optional<size_t> node;
  double ready_at{INF}, dispatch_at{0}, cpu_start{0}, cpu_end{0}, finish{0}, remaining{0}, event_at{INF};
  size_t object_index{0};
  std::vector<Object> objects;
  Object output;
  std::vector<size_t> children;
};
struct Worker {
  std::string machine_id;
  Allocation allocation;
  double speed;
  Cache cache;
  int64_t busy{0};
};

class Simulator {
 public:
  Simulator(const Input& input, const Candidate& plan, Evaluation& out, EvaluationOptions options)
      : input_(input), out_(out), options_(options), network_(input) {
    for (const auto& m : input.machines) {
      for (const auto& r : m.fixed_roles) if (r == "data") data_id_ = m.id;
      for (const auto& mp : plan.machines) if (mp.machine_id == m.id) {
        for (const auto& a : mp.allocations) {
          // Unused optional roles may have unknown speed; no job can use them.
          workers_.push_back({m.id, a, m.cpu_score.value_or(std::numeric_limits<double>::quiet_NaN()), Cache{a.cache_bytes}, 0});
        }
      }
    }
    std::sort(workers_.begin(), workers_.end(), [](const auto& a, const auto& b) { return a.allocation.node_id < b.allocation.node_id; });
    for (const auto& name : ROLE_NAMES) out.roles.push_back(RoleMetrics{name});
    generate();
    for (const auto& j : jobs_) if (!j.dependency) arrivals_.emplace(j.ready_at, j.id);
  }

  void run() {
    size_t done = 0;
    while (done < jobs_.size()) {
      // Complete all events at this timestamp before any new dispatch.
      while (!arrivals_.empty() && arrivals_.begin()->first <= now_) {
        enqueue(jobs_[arrivals_.begin()->second]);
        arrivals_.erase(arrivals_.begin());
      }
      bool changed;
      do {
        changed = false;
        // Only running jobs can complete. Preserve the original job-ID
        // order for simultaneous transfers sharing a network calendar.
        for (auto it = active_.begin(); it != active_.end();) {
          auto& j = jobs_[*it++];
          if (j.phase == Phase::downloading && j.event_at <= now_) {
            workers_[*j.node].cache.put(j.objects[j.object_index]); ++j.object_index; fetch(j); changed = true;
          }
          if (j.phase == Phase::computing && j.remaining <= 0) {
            j.cpu_end = now_; begin_upload(j); changed = true;
          }
          if (j.phase == Phase::uploading && j.event_at <= now_) {
            finish(j); active_.erase(j.id); ++done; changed = true;
          }
        }
      } while (changed);
      dispatch();
      if (done == jobs_.size()) break;
      if (std::any_of(active_.begin(), active_.end(), [&](size_t id) {
        const auto& j = jobs_[id];
        return (j.phase == Phase::downloading || j.phase == Phase::uploading) && j.event_at <= now_;
      })) continue;
      double next = arrivals_.empty() ? INF : arrivals_.begin()->first;
      auto rates = cpu_rates();
      for (auto id : active_) {
        const auto& j = jobs_[id];
        if (j.phase == Phase::downloading || j.phase == Phase::uploading)
          next = std::min(next, j.event_at);
        if (j.phase == Phase::computing) next = std::min(next, now_ + j.remaining / rates[*j.node]);
      }
      ensure(std::isfinite(next) && next >= now_, "simulation cannot advance: invalid dependency, resource or overflowing time");
      // A CPU event smaller than the representable clock quantum completes at
      // the next representable instant; never spin or silently skip work.
      if (next == now_) next = std::nextafter(now_, INF);
      for (auto id : active_) {
        auto& j = jobs_[id];
        if (j.phase != Phase::computing) continue;
        double dt = next - now_; double rate = rates[*j.node];
        if (dt >= j.remaining / rate) j.remaining = 0;
        else j.remaining -= dt * rate;
      }
      now_ = next;
    }
    out_.makespan_ms = now_;
    if (options_.trace) for (const auto& j : jobs_) {
      const auto& w = workers_[*j.node];
      out_.jobs.push_back({j.id, ROLE_NAMES[j.role], input_.problems[j.problem].id, w.allocation.node_id, w.machine_id,
        static_cast<int64_t>(j.submission), j.sequence, j.dependency, j.ready_at, j.dispatch_at, j.cpu_start, j.cpu_end, j.finish});
    }
  }

 private:
  void generate() {
    // Stable round-robin problem order creates synthetic arrivals without
    // inventing a known future source/test hash list.
    std::vector<size_t> order(input_.problems.size()); std::iota(order.begin(), order.end(), 0);
    std::sort(order.begin(), order.end(), [&](size_t a, size_t b) { return input_.problems[a].id < input_.problems[b].id; });
    int64_t submissions = 0;
    for (const auto& q : input_.problems) sum_bytes(submissions, q.expected_submissions.value());
    size_t enqueue = 0;
    for (int64_t round = 0; enqueue < static_cast<size_t>(submissions); ++round) for (auto p : order) {
      const auto& q = input_.problems[p]; if (round >= q.expected_submissions.value()) continue;
      double arrival = input_.arrival_pattern == "uniform" && submissions > 1
        ? input_.window_ms.value() * (static_cast<double>(enqueue) / static_cast<double>(submissions - 1)) : 0;
      auto prefix = q.id + "/s" + std::to_string(enqueue);
      auto compile = add_job(p, enqueue, 0, 0, {}, arrival);
      jobs_[compile].objects = {{prefix + "/source", q.artifacts->source_bytes.value(), false}};
      jobs_[compile].output = {prefix + "/bin", q.artifacts->binary_bytes.value(), false};
      for (int64_t t = 1; t <= q.test_case_count.value(); ++t) {
        auto eval = add_job(p, enqueue, t, 1, compile, INF);
        auto case_id = q.id + "/t" + std::to_string(t);
        jobs_[eval].objects = {{prefix + "/bin", q.artifacts->binary_bytes.value()},
          {case_id + "/input", q.input_bytes_per_case.value()}};
        // run_raw needs only the input and executable. The checker fetches the answer.
        if (q.judge_mode != "special")
          jobs_[eval].objects.push_back({case_id + "/answer", q.artifacts->answer_bytes_per_case.value()});
        if (q.judge_mode == "special") {
          jobs_[eval].output = {prefix + "/t" + std::to_string(t) + "/output", q.output_bytes_per_case.value(), false};
          auto special = add_job(p, enqueue, t, 2, eval, INF);
          jobs_[special].objects = {{case_id + "/input", q.input_bytes_per_case.value()},
            {jobs_[eval].output.id, q.output_bytes_per_case.value()}, {case_id + "/answer", q.artifacts->answer_bytes_per_case.value()},
            {q.id + "/checker", q.artifacts->checker_bytes.value()}};
        }
      }
      ++enqueue;
    }
  }
  size_t add_job(size_t p, size_t s, int64_t t, int role, std::optional<size_t> parent, double arrival) {
    size_t id = jobs_.size();
    Job j{}; j.id = id; j.problem = p; j.submission = s; j.sequence = t; j.role = role; j.dependency = parent; j.ready_at = arrival;
    jobs_.push_back(std::move(j)); if (parent) jobs_[*parent].children.push_back(id); return id;
  }
  void comparison(size_t cases, size_t nodes) {
    if (nodes && cases > (options_.max_dispatch_comparisons - comparisons_) / nodes) throw std::length_error("dispatch comparison limit reached");
    comparisons_ += cases * nodes;
  }
  void enqueue(Job& j) {
    j.phase = Phase::ready;
    if (j.role == 1) eval_ready_[j.submission].insert(j.id);
    else shared_ready_[j.role].emplace(j.ready_at, j.submission, j.sequence, j.id);
  }
  void dispatch() {
    // Shared compile/special consumers: deterministic FCFS + free-node ID tie.
    // This is a modelling convention, not a new online routing algorithm.
    for (int role : {0, 2}) {
      auto& queue = shared_ready_[role];
      while (!queue.empty()) {
        auto id = std::get<3>(*queue.begin());
        comparison(1, workers_.size());
        auto w = std::find_if(workers_.begin(), workers_.end(), [&](const auto& n) { return role_index(n.allocation.role) == role && n.busy < n.allocation.slots; });
        if (w == workers_.end()) break;
        queue.erase(queue.begin());
        start(jobs_[id], static_cast<size_t>(w - workers_.begin()));
      }
    }
    std::vector<EvalNode> nodes;
    for (size_t n = 0; n < workers_.size(); ++n) {
      const auto& w = workers_[n]; if (w.allocation.role != "eval") continue;
      nodes.push_back({n, w.allocation.node_id, w.allocation.slots, w.busy, HEARTBEAT_LOAD * static_cast<double>(w.busy), w.cache.ids()});
    }
    const auto available = [&] {
      return std::any_of(nodes.begin(), nodes.end(), [](const auto& n) { return n.running < n.slots; });
    };
    if (!available()) return;
    while (available() && !eval_ready_.empty()) {
      auto& [s, ids] = *eval_ready_.begin();
      std::vector<ReadyEval> ready;
      for (auto id : ids) {
        const auto& j = jobs_[id];
        const auto& q = input_.problems[j.problem];
        ready.push_back({j.id, static_cast<int64_t>(s), j.sequence, std::max(500.0, q.time_limit_ms.value() + 500.0), j.objects.front().id, ""});
      }
      while (!ready.empty() && available()) {
        comparison(ready.size(), nodes.size()); auto choice = choose_eval(ready, nodes);
        if (!choice) return;
        start(jobs_[choice->job], choice->node);
        for (auto& n : nodes) if (n.key == choice->node) { ++n.running; n.load_score += choice->estimate_ms; }
        ids.erase(choice->job);
        std::erase_if(ready, [&](const auto& c) { return c.key == choice->job; });
      }
      if (ids.empty()) eval_ready_.erase(eval_ready_.begin());
    }
  }
  void start(Job& j, size_t node) {
    active_.insert(j.id);
    auto& w = workers_[node]; ++w.busy; j.node = node; j.dispatch_at = now_;
    const auto& q = input_.problems[j.problem];
    const auto& c = j.role == 0 ? q.compile : j.role == 1 ? q.eval : q.special.value();
    j.remaining = service_cost(c); ++out_.roles[j.role].operations; out_.roles[j.role].cpu_work_ms += j.remaining;
    ensure(std::isfinite(out_.roles[j.role].cpu_work_ms), "CPU work total overflow"); fetch(j);
  }
  double transfer(Job& j, const Object& o, bool upload) {
    const auto& w = workers_[*j.node]; auto t = network_.reserve(w.machine_id, o.bytes, now_);
    if (w.machine_id == data_id_) sum_bytes(out_.local_object_bytes, o.bytes);
    else if (upload) { sum_bytes(out_.upload_bytes, o.bytes); sum_bytes(out_.roles[j.role].upload_bytes, o.bytes); }
    else { sum_bytes(out_.download_bytes, o.bytes); sum_bytes(out_.roles[j.role].download_bytes, o.bytes); }
    if (options_.trace && o.bytes > 0) out_.transfers.push_back({j.id, w.machine_id,
      w.machine_id == data_id_ ? "local" : upload ? "upload" : "download", o.id, o.bytes, t.start_ms, t.finish_ms});
    return t.finish_ms;
  }
  void fetch(Job& j) {
    auto& w = workers_[*j.node];
    while (j.object_index < j.objects.size()) {
      const auto& o = j.objects[j.object_index];
      if (o.cacheable && w.cache.has(o.id)) { ++out_.roles[j.role].cache_hits; ++j.object_index; continue; }
      ++out_.roles[j.role].cache_misses;
      j.event_at = transfer(j, o, false); j.phase = Phase::downloading;
      return;
    }
    j.phase = Phase::computing; j.cpu_start = now_; j.event_at = INF;
  }
  void begin_upload(Job& j) {
    j.phase = Phase::uploading;
    j.event_at = j.output.bytes > 0 ? transfer(j, j.output, true) : now_;
  }
  void finish(Job& j) {
    j.phase = Phase::done; j.finish = now_; j.event_at = INF; --workers_[*j.node].busy;
    for (auto child : j.children) { jobs_[child].ready_at = now_; enqueue(jobs_[child]); }
  }
  std::vector<double> cpu_rates() const {
    std::vector<int64_t> computing(workers_.size(), 0);
    for (auto id : active_) if (jobs_[id].phase == Phase::computing) ++computing[*jobs_[id].node];
    std::vector<double> rates(workers_.size(), 0);
    for (size_t i = 0; i < workers_.size(); ++i) if (computing[i]) {
      rates[i] = workers_[i].speed * std::min(1.0, workers_[i].allocation.cpu_cores / static_cast<double>(computing[i]));
      ensure(std::isfinite(rates[i]) && rates[i] > 0, "invalid/overflowing effective CPU rate");
    }
    return rates;
  }
  const Input& input_; Evaluation& out_; EvaluationOptions options_; NetworkCalendar network_;
  std::string data_id_; std::vector<Worker> workers_; std::vector<Job> jobs_;
  std::set<std::pair<double, size_t>> arrivals_;
  std::set<size_t> active_;
  std::set<std::tuple<double, size_t, int64_t, size_t>> shared_ready_[3];
  std::map<size_t, std::set<size_t>> eval_ready_;
  double now_{0}; size_t comparisons_{0};
};
}  // namespace

std::optional<EvalChoice> choose_eval(const std::vector<ReadyEval>& cases, const std::vector<EvalNode>& nodes) {
  std::optional<EvalChoice> best;
  std::tuple<double, int64_t, int64_t, std::string> best_rank;
  for (const auto& c : cases) for (const auto& n : nodes) {
    if (n.running >= n.slots) continue;
    ensure(std::isfinite(c.estimate_ms) && c.estimate_ms >= 0 && std::isfinite(n.load_score) && n.load_score >= 0, "invalid dispatch snapshot");
    bool hit = cached(c, n); double estimate = std::max(1.0, c.estimate_ms == 0 ? 1500.0 : c.estimate_ms);
    double score = estimate + (hit ? 0 : TRANSFER_PENALTY) + n.load_score;
    ensure(std::isfinite(score), "dispatch score overflow");
    auto rank = std::tuple{score, c.enqueue_seq, c.sequence, n.node_id};
    if (!best || rank < best_rank) { best = EvalChoice{c.key, n.key, score, estimate, hit}; best_rank = rank; }
  }
  return best;
}

namespace {
void artifact_information(const Input& input, Inspection& check) {
  for (size_t i = 0; i < input.problems.size(); ++i) {
    const auto& q = input.problems[i]; if (q.expected_submissions && *q.expected_submissions == 0) continue;
    auto p = "/problems/" + std::to_string(i) + "/artifacts";
    if (!q.artifacts) { need(check, p, "source, binary, answer and checker sizes needed for transfer evaluation"); continue; }
    for (const auto& [name, value] : std::vector<std::pair<std::string, Count>>{
        {"source_bytes", q.artifacts->source_bytes}, {"binary_bytes", q.artifacts->binary_bytes}, {"answer_bytes_per_case", q.artifacts->answer_bytes_per_case}})
      if (!value) need(check, p + "/" + name, "object size is unknown; cannot count as zero bytes");
    if (q.judge_mode == "special" && !q.artifacts->checker_bytes) need(check, p + "/checker_bytes", "checker size is unknown");
  }
}
}  // namespace

Inspection inspect_evaluation_input(const Input& input) {
  auto result = inspect(input);
  artifact_information(input, result);
  return result;
}

Evaluation evaluate(const Input& input, const Candidate& candidate, EvaluationOptions options) {
  Evaluation out; out.input_sha256 = input.input_sha256; out.inspection = inspect_candidate(input, candidate);
  out.configuration_json = configuration_json(candidate);
  out.configuration_sha256 = algoos::protocol::hash_field(out.configuration_json);
  auto& check = out.inspection;
  std::erase_if(check.diagnostics, [](const auto& s) { return s.starts_with("P2 model inspection only:"); });
  artifact_information(input, check);
  check.diagnostics.push_back("P3.1 given-candidate simulation only; no role search, greedy construction, annealing or deployment.");
  if (check.status != "model_ready") { out.status = check.status; return out; }
  uint64_t count = 0;
  for (const auto& d : check.demands) {
    ensure(d.operations.has_value(), "unknown operation count after inspection");
    auto n = static_cast<uint64_t>(*d.operations);
    if (n > options.max_operations || count > options.max_operations - n) {
      out.status = "model_limit"; check.diagnostics.push_back("synthetic operation count exceeds model limit " + std::to_string(options.max_operations) + "; no sampling or partial metrics"); return out;
    }
    count += n;
  }
  // These conventions are part of the evaluated scenario and must accompany
  // all later algorithm comparisons.
  check.assumptions.push_back({"/workload", "successful all_cases pipeline; distinct source/bin/output per synthetic submission; input/answer/checker shared by problem/case", "\"synthetic_all_cases\""});
  check.assumptions.push_back({"/runtime_policy", "eval snapshot score mirrors cache_aware; instantaneous heartbeat with 1500ms/busy slot; compile/special shared consumers modelled FCFS with node-ID tie", "\"ideal_heartbeat\""});
  check.assumptions.push_back({"/machines", "each job is single-threaded; active compute slots equally share their role CPU quota, capped at one core per job; no quota borrowing", "\"processor_sharing\""});
  check.assumptions.push_back({"/workload/cache_state", "per-instance cache, write-time FIFO eviction matching LocalCache; concurrent misses can duplicate transfers; no content dedup across submissions", "\"cold_fifo\""});
  check.assumptions.push_back({"/machines", "serialized data and machine links in both directions; co-located data access has no NIC cost; disk and message/DB/heartbeat latency omitted", "\"shared_data_link\""});
  try { Simulator(input, candidate, out, options).run(); out.status = "evaluated"; }
  catch (const std::length_error& e) {
    out.status = "model_limit"; out.makespan_ms.reset();
    out.download_bytes = out.upload_bytes = out.local_object_bytes = 0;
    out.roles.clear(); out.jobs.clear(); out.transfers.clear();
    out.inspection.diagnostics.push_back(e.what());
  }
  return out;
}

std::string evaluation_json(const Evaluation& r, bool trace) {
  auto j = Json::parse(to_json(Input{}, r.inspection));
  j.add_string("kind", "role_plan_evaluation"); j.add_string("status", r.status); j.add_string("input_sha256", r.input_sha256);
  j.add_string("configuration_sha256", r.configuration_sha256); j.add("evaluated_configuration", Json::parse(r.configuration_json));
  j.add_string("objective", "estimated_makespan_ms");
  if (r.makespan_ms) {
    auto m = Json::object(); m.add("estimated_makespan_ms", json_object_new_double(*r.makespan_ms));
    m.add_int("estimated_download_bytes", r.download_bytes); m.add_int("estimated_upload_bytes", r.upload_bytes); m.add_int("local_object_bytes", r.local_object_bytes);
    j.add("estimated_metrics", std::move(m));
  } else j.add_null("estimated_metrics");
  j.add_string("runtime_policy", "cache_aware");
  auto roles = Json::array();
  for (const auto& x : r.roles) {
    auto a = Json::object(); a.add_string("role", x.role); a.add_int("operations", x.operations);
    a.add("reference_cpu_work_ms", json_object_new_double(x.cpu_work_ms)); a.add_int("download_bytes", x.download_bytes); a.add_int("upload_bytes", x.upload_bytes);
    a.add_int("object_cache_hits", x.cache_hits); a.add_int("object_cache_misses", x.cache_misses); json_object_array_add(roles.get(), a.release());
  }
  j.add("evaluated_roles", std::move(roles));
  if (trace) {
    auto jobs = Json::array();
    for (const auto& x : r.jobs) {
      auto a = Json::object(); a.add_int("synthetic_job", static_cast<int64_t>(x.id)); a.add_string("role", x.role); a.add_string("problem_id", x.problem_id);
      a.add_string("node_id", x.node_id); a.add_string("machine_id", x.machine_id); a.add_int("synthetic_submission", x.submission); a.add_int("sequence", x.sequence);
      if (x.dependency) a.add_int("dependency", static_cast<int64_t>(*x.dependency)); else a.add_null("dependency");
      for (const auto& [key, value] : std::vector<std::pair<std::string, double>>{{"ready_ms", x.ready_ms}, {"dispatch_ms", x.dispatch_ms}, {"cpu_start_ms", x.cpu_start_ms}, {"cpu_finish_ms", x.cpu_finish_ms}, {"finish_ms", x.finish_ms}})
        a.add(key, json_object_new_double(value));
      json_object_array_add(jobs.get(), a.release());
    }
    j.add("synthetic_trace", std::move(jobs));
    auto transfers = Json::array();
    for (const auto& x : r.transfers) {
      auto a = Json::object(); a.add_int("synthetic_job", static_cast<int64_t>(x.job)); a.add_string("machine_id", x.machine_id);
      a.add_string("direction", x.direction); a.add_string("synthetic_object", x.object_id); a.add_int("bytes", x.bytes);
      a.add("start_ms", json_object_new_double(x.start_ms)); a.add("finish_ms", json_object_new_double(x.finish_ms)); json_object_array_add(transfers.get(), a.release());
    }
    j.add("synthetic_transfers", std::move(transfers));
  }
  return j.dump();
}

int evaluate_cli(int argc, char** argv) {
  try {
    std::string input, plan; bool trace = false;
    for (int i = 2; i < argc; ++i) {
      std::string key = argv[i];
      if (key == "--trace") { ensure(!trace, "duplicate --trace"); trace = true; continue; }
      ensure(key == "--input" || key == "--plan", "evaluate accepts --input, --plan and optional --trace");
      ensure(i + 1 < argc, "option value is absent");
      auto& value = key == "--input" ? input : plan; ensure(value.empty(), "duplicate option"); value = argv[++i];
    }
    ensure(!input.empty() && !plan.empty(), "usage: algoos-plan evaluate --input role_input.json --plan candidate.json [--trace]");
    auto result = evaluate(read_input(input), read_candidate(plan), {.trace = trace});
    std::cout << evaluation_json(result, trace) << '\n';
    return result.status == "evaluated" ? 0 : result.status == "needs_information" ? 2 : 1;
  } catch (const std::exception& e) {
    auto j = Json::object(); j.add_string("kind", "role_plan_evaluation"); j.add_int("version", 2); j.add_string("status", "invalid_input");
    j.add_bool("deployment_ready", false); j.add_null("estimated_metrics"); j.add_string("error", e.what()); std::cout << j.dump() << '\n'; return 1;
  }
}
}  // namespace algoos::planning::roles
