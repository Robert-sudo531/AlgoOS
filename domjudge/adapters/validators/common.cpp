#include "algoos/runner/comparator.hpp"
#include <array>
#include <fstream>
#include <iostream>
#include <string>

int main(int argc, char** argv) {
  if (argc < 4) return 1;
  std::ifstream input(argv[1]), answer(argv[2], std::ios::binary);
  if (!input.good() || !answer.good()) return 1;
  auto read = [](std::istream& source, std::string& result) {
    std::array<char, 65536> buffer;
    while (source.read(buffer.data(), buffer.size()) || source.gcount()) {
      result.append(buffer.data(), source.gcount());
      if (result.size() > 64 * 1024 * 1024) return false;
    }
    return !source.bad();
  };
  std::string expected, actual;
  if (!read(answer, expected)) return 1;
  if (!read(std::cin, actual)) return 43;
  expected = algoos::runner::normalize_common(expected);
  actual = algoos::runner::normalize_common(actual);
  return algoos::runner::compare_common(actual, expected, expected.size()).matches ? 42 : 43;
}
