/**
 * Validate CF991F using the archived optimal-length answer as the length oracle.
 * Usage follows AlgoOS: checker input participant-output answer.
 * Arithmetic saturates at n+1 to reject overflow without constructing big integers.
 */
#include <cstdint>
#include <fstream>
#include <stdexcept>
#include <string>
#include <string_view>

namespace {
class Expression {
 public:
  Expression(std::string_view text, uint64_t limit) : text_(text), limit_(limit) {}

  uint64_t evaluate() {
    const auto value = sum();
    if (position_ != text_.size()) throw std::runtime_error("invalid expression");
    return value;
  }

 private:
  uint64_t add(uint64_t a, uint64_t b) const {
    return a >= limit_ || b >= limit_ || a > limit_ - b ? limit_ : a + b;
  }
  uint64_t multiply(uint64_t a, uint64_t b) const {
    if (a == 0 || b == 0) return 0;
    return a >= limit_ || b >= limit_ || a > limit_ / b ? limit_ : a * b;
  }
  bool consume(char c) {
    if (position_ == text_.size() || text_[position_] != c) return false;
    ++position_;
    return true;
  }
  uint64_t number() {
    const auto begin = position_;
    uint64_t result = 0;
    while (position_ < text_.size() && text_[position_] >= '0' && text_[position_] <= '9') {
      result = add(multiply(result, 10), static_cast<uint64_t>(text_[position_++] - '0'));
    }
    if (begin == position_) throw std::runtime_error("expected integer");
    return result;
  }
  uint64_t power() {
    auto base = number();
    if (!consume('^')) return base;
    auto exponent = number();
    uint64_t result = 1;
    while (exponent != 0) {
      if ((exponent & 1) != 0) result = multiply(result, base);
      exponent >>= 1;
      if (exponent != 0) base = multiply(base, base);
    }
    return result;
  }
  uint64_t product() {
    auto result = power();
    while (consume('*')) result = multiply(result, power());
    return result;
  }
  uint64_t sum() {
    auto result = product();
    while (consume('+')) result = add(result, product());
    return result;
  }
  std::string_view text_;
  uint64_t limit_;
  size_t position_{0};
};
}

int main(int argc, char** argv) {
  if (argc != 4) return 2;
  std::ifstream input(argv[1]), output(argv[2]), answer(argv[3]);
  uint64_t n;
  std::string candidate, optimal, extra;
  if (!(input >> n) || n < 1 || n > 10000000000ULL || !(answer >> optimal)) return 2;
  // The decimal representation is always a valid upper bound for minimal length.
  if (optimal.size() > std::to_string(n).size()) return 2;
  try {
    if (Expression(optimal, n + 1).evaluate() != n) return 2;
  } catch (...) { return 2; }
  if (!(output >> candidate) || output >> extra || candidate.size() != optimal.size()) return 1;
  try {
    return Expression(candidate, n + 1).evaluate() == n ? 0 : 1;
  } catch (...) { return 1; }
}
