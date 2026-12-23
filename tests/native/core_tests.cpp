#include <arpa/inet.h>
#include <csignal>
#include <fcntl.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>

#include <array>
#include <barrier>
#include <chrono>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <latch>
#include <stdexcept>
#include <string>
#include <thread>
#include <vector>

#include "algoos/protocol/digest.hpp"
#include "algoos/protocol/json.hpp"
#include "algoos/runner/comparator.hpp"
#include "algoos/sandbox/classify.hpp"
#include "algoos/sandbox/sandbox.hpp"
#include "algoos/worker/cancel_registry.hpp"
#include "algoos/worker/socket_server.hpp"

namespace {
namespace fs = std::filesystem;
using algoos::sandbox::Evidence;
using algoos::sandbox::Limits;
using algoos::sandbox::Reason;
using algoos::sandbox::Verdict;

int failures = 0;

void expect(bool condition, const std::string& label) {
  if (!condition) {
    std::cerr << "FAIL: " << label << '\n';
    ++failures;
  } else {
    std::cout << "ok: " << label << '\n';
  }
}

void test_digest() {
  expect(algoos::protocol::sha256_hex("abc") ==
             "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
         "sha256 abc");
  expect(algoos::protocol::sha256_hex("") ==
             "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
         "sha256 empty");
  expect(algoos::protocol::valid_hash("sha256:" + algoos::protocol::sha256_hex("abc")),
         "hash wire format");
}

void test_json() {
  auto parsed = algoos::protocol::Json::parse(R"({"ver":1,"name":"中文","nested":{"a":true}})");
  expect(algoos::protocol::int_field(parsed.get(), "ver") == 1, "json int");
  expect(algoos::protocol::string_field(parsed.get(), "name") == "中文", "json utf-8");
  bool rejected = false;
  try {
    (void)algoos::protocol::Json::parse(R"({"a":1,"a":2})");
  } catch (const std::exception&) {
    rejected = true;
  }
  expect(rejected, "duplicate keys rejected");
  rejected = false;
  try {
    (void)algoos::protocol::Json::parse(R"({"a":9223372036854775808})");
  } catch (const std::exception&) {
    rejected = true;
  }
  expect(rejected, "overflowing integer rejected");
  rejected = false;
  try {
    (void)algoos::protocol::Json::parse(R"({"a":NaN})");
  } catch (const std::exception&) {
    rejected = true;
  }
  expect(rejected, "NaN rejected");
}

void test_compare() {
  using algoos::runner::normalize_common;
  expect(normalize_common("a\r\nb  \r\n\n") == "a\nb", "normalize crlf + trailing blanks");
  expect(normalize_common(" x \t\n") == " x", "preserve leading space");
  bool truncated = false;
  std::string error;
  const auto temporary = fs::temp_directory_path() / "algoos-unit-compare";
  fs::create_directories(temporary);
  {
    std::ofstream output(temporary / "out");
    output << "hello\n";
  }
  const auto bytes = algoos::runner::read_bounded((temporary / "out").string(), 8, truncated, error);
  expect(bytes.has_value() && *bytes == std::string("hello\n") && !truncated, "read bounded exact");
  truncated = false;
  const auto capped = algoos::runner::read_bounded((temporary / "out").string(), 3, truncated, error);
  expect(capped.has_value() && capped->size() == 3 && truncated, "read bounded truncated");
  const auto path = (temporary / "out").string();
  const auto small = algoos::runner::read_bounded(path, 64LL << 20, truncated, error);
  expect(small && *small == "hello\n" && !truncated && small->capacity() < 1024,
         "a large cap does not preallocate for a small answer");
  std::string binary(32768, 'x');
  binary[16383] = '\0';
  binary[16384] = '\r';
  std::ofstream(path, std::ios::binary).write(binary.data(), 32768);
  const auto exact = algoos::runner::read_bounded(path, 32768, truncated, error);
  expect(exact && *exact == binary && !truncated, "exact multi-chunk cap preserves binary data");
  const auto over = algoos::runner::read_bounded(path, 16384, truncated, error);
  expect(over && *over == binary.substr(0, 16384) && truncated, "truncated at chunk boundary");
  std::ofstream(path, std::ios::trunc).close();
  const auto empty = algoos::runner::read_bounded(path, 1, truncated, error);
  expect(empty && empty->empty() && !truncated, "empty answer");
  expect(!algoos::runner::read_bounded(path, 0, truncated, error), "invalid read cap");
  fs::remove_all(temporary);
  expect(!algoos::runner::read_bounded(path, 4, truncated, error), "missing answer");
}

Evidence base_evidence() {
  Evidence evidence;
  evidence.started = true;
  evidence.wifexited = true;
  evidence.exit_code = 0;
  evidence.cpu_ms = 100;
  evidence.wall_ms = 120;
  evidence.ru_maxrss_bytes = 1024;
  evidence.cgroup_memory_peak = 2048;
  evidence.out_size = 10;
  return evidence;
}

void test_classify() {
  Limits limits{1000, 3000, 256LL << 20, 10};
  Evidence evidence = base_evidence();
  expect(algoos::sandbox::classify(evidence, limits) == std::nullopt, "healthy needs compare");

  evidence.oom_kill = 1;
  auto decision = algoos::sandbox::classify(evidence, limits);
  expect(decision && decision->verdict == Verdict::MLE && decision->reason == Reason::OOM_KILL,
         "OOM takes priority");

  evidence = base_evidence();
  evidence.wifsignaled = true;
  evidence.wifexited = false;
  evidence.term_sig = SIGKILL;
  evidence.wall_dog_fired = true;
  decision = algoos::sandbox::classify(evidence, limits);
  expect(decision && decision->verdict == Verdict::TLE &&
             decision->reason == Reason::WALL_TIMEOUT, "wall timeout");

  evidence = base_evidence();
  evidence.wifsignaled = true;
  evidence.wifexited = false;
  evidence.term_sig = SIGSEGV;
  decision = algoos::sandbox::classify(evidence, limits);
  expect(decision && decision->verdict == Verdict::RE && decision->reason == Reason::CRASH_SIGNAL,
         "crash signal");

  evidence = base_evidence();
  evidence.exit_code = 3;
  evidence.wifexited = true;
  decision = algoos::sandbox::classify(evidence, limits);
  expect(decision && decision->verdict == Verdict::RE &&
             decision->reason == Reason::NONZERO_EXIT, "non-zero exit");

  evidence = base_evidence();
  evidence.cgroup_memory_peak = limits.mem_bytes + 1;
  decision = algoos::sandbox::classify(evidence, limits);
  expect(decision && decision->verdict == Verdict::MLE &&
             decision->reason == Reason::MEM_PEAK_OVER, "memory peak");

  evidence = base_evidence();
  evidence.cpu_ms = limits.cpu_ms + 1;
  decision = algoos::sandbox::classify(evidence, limits);
  expect(decision && decision->verdict == Verdict::TLE &&
             decision->reason == Reason::CPU_TIMEOUT, "cpu time over");

  evidence = base_evidence();
  evidence.out_size = limits.out_bytes + 1;
  decision = algoos::sandbox::classify(evidence, limits);
  expect(decision && decision->verdict == Verdict::WA &&
             decision->reason == Reason::OUTPUT_LIMIT, "output size over");

  expect(algoos::sandbox::name(Verdict::WA) == "WA", "verdict name");
}

void test_cancel_registry() {
  algoos::worker::CancelRegistry registry;
  // host_pid=0 is inert: we only exercise the registry state machine.
  expect(registry.attach("f", "f:01:1", 1, 0, 0), "cancel attach lower sequence");
  expect(registry.attach("f", "f:03:1", 3, 0, 0), "cancel attach higher sequence");
  expect(registry.active_count() == 2, "cancel registry tracks two active cases");

  registry.cancel_submission("f", 2, "SHORT_CIRCUITED");
  expect(!registry.cancelled("f", "f:01:1", 1), "short circuit keeps lower sequence");
  expect(registry.cancelled("f", "f:03:1", 3), "short circuit cancels higher sequence");
  expect(registry.active_count() == 1, "short circuit kills only higher sequence");
  expect(registry.reason("f", "f:03:1", 3) == "SHORT_CIRCUITED", "short circuit reason");

  registry.cancel_submission("f", std::nullopt, "USER_CANCELLED");
  expect(registry.cancelled("f", "f:01:1", 1), "submission cancel covers lower sequence");
  expect(registry.reason("f", "f:01:1", 1) == "USER_CANCELLED", "submission cancel reason");
  expect(registry.active_count() == 0, "submission cancel kills every active case");

  registry.attach("g", "g:02:1", 2, 0, 0);
  registry.attach("g", "g:04:1", 4, 0, 0);
  registry.cancel_submission("g", 4, "SHORT_CIRCUITED");
  registry.cancel_submission("g", 2, "SHORT_CIRCUITED");
  expect(registry.cancelled("g", "g:02:1", 2) == false, "narrowed boundary keeps seq 2");
  expect(registry.cancelled("g", "g:04:1", 4), "narrowed boundary still cancels seq 4");
}

void test_sandbox() {
  if (geteuid() != 0) {
    std::cout << "skip: sandbox test requires root\n";
    return;
  }
  const auto root = fs::temp_directory_path() / ("algoos-unit-sandbox-" + std::to_string(getpid()));
  const auto work = root / "work";
  fs::create_directories(work);
  {
    std::ofstream input(work / "input");
    input << "1 2\n";
  }
  algoos::sandbox::RunRequest request;
  request.executable = "/bin/cat";
  request.input = (work / "input").string();
  request.work_dir = (work / "run").string();
  request.limits = Limits{1000, 3000, 256LL << 20, 64};
  request.config.use_cgroup = true;
  request.config.use_seccomp = true;
  request.config.use_namespaces = true;
  const auto result = algoos::sandbox::run(request);
  if (result.evidence.setup_failed) {
    std::cerr << "sandbox setup error: " << result.setup_error << "\n";
    for (const auto& warning : result.warnings) std::cerr << "warning: " << warning << "\n";
  }
  if (!result.evidence.wifexited || result.evidence.exit_code != 0)
    std::cerr << "sandbox cat exit=" << result.evidence.exit_code << " signal=" << result.evidence.term_sig
              << " stderr=" << result.stderr_tail << "\n";
  expect(!result.evidence.setup_failed, "sandbox setup succeeds");
  expect(result.evidence.wifexited && result.evidence.exit_code == 0, "sandbox child exits 0");
  expect(result.evidence.out_size == 4, "sandbox output captured");
  expect(result.evidence.cgroup_memory_peak.has_value(), "cgroup memory peak recorded");
  expect(result.sandbox_mode == "full", "sandbox reports full isolation");
  const auto& timing = result.evidence.timing;
  expect(timing.run_us / 1000 == result.evidence.wall_ms && timing.run_us > 0,
         "diagnostics preserve verdict wall time");
  expect(timing.cgroup_attached && timing.prepare_us >= timing.cgroup_prepare_us &&
             timing.cleanup_us >= timing.cgroup_cleanup_us,
         "per-run cgroup times nested in prepare and cleanup");

  algoos::sandbox::RunRequest failing;
  failing.executable = "/bin/sh";
  failing.arguments = {"-c", "kill -SEGV $$"};
  failing.input = (work / "input").string();
  failing.work_dir = (work / "run2").string();
  failing.limits = Limits{1000, 3000, 256LL << 20, 64};
  const auto crashed = algoos::sandbox::run(failing);
  if (crashed.evidence.setup_failed) std::cerr << "crash case setup: " << crashed.setup_error << "\n";
  expect(crashed.evidence.wifsignaled && crashed.evidence.term_sig == SIGSEGV,
         "crash signal observed");

  algoos::sandbox::RunRequest slow;
  slow.executable = "/bin/sleep";
  slow.arguments = {"5"};
  slow.input = (work / "input").string();
  slow.work_dir = (work / "run3").string();
  slow.limits = Limits{100, 150, 256LL << 20, 64};
  const auto timed = algoos::sandbox::run(slow);
  if (timed.evidence.setup_failed) std::cerr << "timeout case setup: " << timed.setup_error << "\n";
  expect(timed.evidence.wall_dog_fired, "wall watchdog fires");
  expect(algoos::sandbox::classify(timed.evidence, slow.limits) &&
             algoos::sandbox::classify(timed.evidence, slow.limits)->verdict == Verdict::TLE,
         "watchdog classifies TLE");

  // The A1 pilot exposed false wall timeouts when two launcher threads cloned
  // simultaneously and both child processes performed library setup before exec.
  std::barrier start(2);
  std::array<bool, 2> concurrent_ok{};
  auto run_parallel = [&](std::size_t slot) {
    auto concurrent = request;
    concurrent.work_dir = (work / ("parallel-" + std::to_string(slot))).string();
    start.arrive_and_wait();
    for (int i = 0; i < 64; ++i) {
      const auto child = algoos::sandbox::run(concurrent);
      if (child.evidence.setup_failed || child.evidence.wall_dog_fired ||
          !child.evidence.wifexited || child.evidence.exit_code != 0 ||
          child.evidence.out_size != 4 || child.sandbox_mode != "full") return;
    }
    concurrent_ok[slot] = true;
  };
  std::jthread first(run_parallel, 0);
  std::jthread second(run_parallel, 1);
  first.join();
  second.join();
  expect(concurrent_ok[0] && concurrent_ok[1],
         "concurrent sandbox launches complete without spurious wall timeouts");
  fs::remove_all(root);
}

void test_disconnected_rpc_client() {
  const auto path = "/tmp/algoos-rpc-" + std::to_string(getpid()) + ".sock";
  std::latch entered(1), released(1);
  auto handler = [&](algoos::protocol::Json) {
    entered.count_down();
    released.wait();
    return algoos::protocol::Json::parse(R"({"ok":true})");
  };
  algoos::worker::JsonServer server({path, 4, 1, 4}, handler, handler);
  const auto previous = std::signal(SIGPIPE, SIG_DFL);
  server.start();
  const int client = socket(AF_UNIX, SOCK_STREAM, 0);
  sockaddr_un address{};
  address.sun_family = AF_UNIX;
  std::strncpy(address.sun_path, path.c_str(), sizeof(address.sun_path) - 1);
  if (client < 0 || connect(client, reinterpret_cast<sockaddr*>(&address), sizeof(address)) != 0)
    throw std::runtime_error("RPC regression client setup failed");
  const std::string payload = R"({"cmd":"test"})";
  const auto length = htonl(static_cast<uint32_t>(payload.size()));
  const std::string frame = std::string(reinterpret_cast<const char*>(&length), sizeof(length)) + payload;
  if (send(client, frame.data(), frame.size(), MSG_NOSIGNAL) != static_cast<ssize_t>(frame.size()))
    throw std::runtime_error("RPC regression client send failed");
  entered.wait();
  // The handler cannot return until after its peer has closed. The original
  // write() kills this test with SIGPIPE when the worker sends its response.
  shutdown(client, SHUT_RDWR);
  close(client);
  released.count_down();
  server.stop();
  std::signal(SIGPIPE, previous);
  expect(true, "disconnected RPC client leaves worker alive");
}

}  // namespace

int main() {
  try {
    test_digest();
    test_json();
    test_compare();
    test_cancel_registry();
    test_classify();
    test_disconnected_rpc_client();
    test_sandbox();
    if (failures == 0) std::cout << "all unit tests passed\n";
    return failures == 0 ? 0 : 1;
  } catch (const std::exception& error) {
    std::cerr << "unit test fatal: " << error.what() << '\n';
    return 1;
  }
}
