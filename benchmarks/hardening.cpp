// What `hardening.py` measures: small programs, each of a kind of code that
// the hardening of the strict preset slows down in its own way. Each one is
// timed by itself.

#include <algorithm>
#include <array>
#include <chrono>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <iostream>
#include <memory>
#include <random>
#include <span>
#include <string>
#include <string_view>
#include <unordered_map>
#include <vector>

namespace {

// Indexing of vectors in a loop that the compiler can vectorize.
double Matrix(int rounds) {
  constexpr std::size_t kSize = 160;
  std::vector<double> a(kSize * kSize);
  std::vector<double> b(kSize * kSize);
  std::vector<double> c(kSize * kSize);
  for (std::size_t i = 0; i < a.size(); ++i) {
    a[i] = static_cast<double>(i % 7);
    b[i] = static_cast<double>(i % 5);
  }
  for (int round = 0; round < rounds; ++round) {
    for (std::size_t i = 0; i < kSize; ++i) {
      for (std::size_t k = 0; k < kSize; ++k) {
        const double factor = a[i * kSize + k];
        for (std::size_t j = 0; j < kSize; ++j) {
          c[i * kSize + j] += factor * b[k * kSize + j];
        }
      }
    }
  }
  return c[kSize + 1];
}

// The algorithms of the standard library, on iterators.
double Sort(int rounds) {
  std::minstd_rand engine(1);
  std::vector<std::uint32_t> numbers(100'000);
  double sum = 0;
  for (int round = 0; round < rounds; ++round) {
    for (std::uint32_t& number : numbers) {
      number = static_cast<std::uint32_t>(engine());
    }
    std::ranges::sort(numbers);
    sum += numbers[numbers.size() / 2];
  }
  return sum;
}

// Allocations, short strings and a hash table.
double Words(int rounds) {
  std::minstd_rand engine(2);
  std::uniform_int_distribution<int> letter('a', 'f');
  double sum = 0;
  for (int round = 0; round < rounds; ++round) {
    std::unordered_map<std::string, int> counts;
    for (int i = 0; i < 100'000; ++i) {
      std::string word;
      for (int j = 0; j < 5; ++j) {
        word.push_back(static_cast<char>(letter(engine)));
      }
      ++counts[word];
    }
    sum += static_cast<double>(counts.size());
  }
  return sum;
}

struct Body {
  std::array<double, 3> position;
  std::array<double, 3> velocity;
};

// Floating-point arithmetic, with little else.
double Bodies(int rounds) {
  std::array<Body, 5> bodies{};
  double start = 1;
  for (Body& body : bodies) {
    body.position = {start, start * 0.5, -start};
    start += 1.5;
  }
  for (int round = 0; round < rounds * 40'000; ++round) {
    for (std::size_t i = 0; i < bodies.size(); ++i) {
      for (std::size_t j = i + 1; j < bodies.size(); ++j) {
        std::array<double, 3> delta{};
        double square = 0.01;
        for (std::size_t axis = 0; axis < 3; ++axis) {
          delta[axis] = bodies[i].position[axis] - bodies[j].position[axis];
          square += delta[axis] * delta[axis];
        }
        const double pull = 0.001 / (square * std::sqrt(square));
        for (std::size_t axis = 0; axis < 3; ++axis) {
          bodies[i].velocity[axis] -= delta[axis] * pull;
          bodies[j].velocity[axis] += delta[axis] * pull;
        }
      }
    }
    for (Body& body : bodies) {
      for (std::size_t axis = 0; axis < 3; ++axis) {
        body.position[axis] += body.velocity[axis] * 0.001;
      }
    }
  }
  return bodies[0].position[0];
}

class Shape {
 public:
  Shape() = default;
  Shape(const Shape&) = delete;
  Shape& operator=(const Shape&) = delete;
  virtual ~Shape();
  virtual int Step(int value) const = 0;
};

Shape::~Shape() = default;

class Adder final : public Shape {
 public:
  int Step(int value) const override { return (value + 3) % 1009; }
};

class Doubler final : public Shape {
 public:
  int Step(int value) const override { return value * 2 % 1013; }
};

// Many short calls that cannot be inlined.
double Calls(int rounds) {
  std::minstd_rand engine(3);
  std::vector<std::unique_ptr<Shape>> shapes;
  for (int i = 0; i < 1000; ++i) {
    if (engine() % 2 == 0) {
      shapes.push_back(std::make_unique<Adder>());
    } else {
      shapes.push_back(std::make_unique<Doubler>());
    }
  }
  int value = 1;
  for (int round = 0; round < rounds * 1000; ++round) {
    for (const std::unique_ptr<Shape>& shape : shapes) {
      value = shape->Step(value);
    }
  }
  return value;
}

std::uint32_t Checksum(std::span<const std::uint8_t> bytes,
                       std::span<const std::uint32_t> table) {
  std::uint32_t checksum = 0xFFFFFFFFU;
  for (std::size_t i = 0; i < bytes.size(); ++i) {
    checksum = table[(checksum ^ bytes[i]) & 0xFFU] ^ (checksum >> 8U);
  }
  return checksum;
}

// Integers, and an index that the compiler cannot bound.
double Checksums(int rounds) {
  std::vector<std::uint32_t> table(256);
  for (std::uint32_t i = 0; i < 256; ++i) {
    std::uint32_t entry = i;
    for (int bit = 0; bit < 8; ++bit) {
      entry = (entry & 1U) != 0 ? 0xEDB88320U ^ (entry >> 1U) : entry >> 1U;
    }
    table[i] = entry;
  }
  std::vector<std::uint8_t> bytes(1'000'000, 7);
  double sum = 0;
  for (int round = 0; round < rounds; ++round) {
    bytes[static_cast<std::size_t>(round)] = 1;
    sum += Checksum(bytes, table);
  }
  return sum;
}

void Time(std::string_view name, double (*run)(int), int rounds) {
  const auto start = std::chrono::steady_clock::now();
  const double result = run(rounds);
  const std::chrono::duration<double> elapsed =
      std::chrono::steady_clock::now() - start;
  // The result is printed so that it has to be computed.
  std::cout << name << ' ' << elapsed.count() << ' ' << result << '\n';
}

}  // namespace

int main() {
#ifdef NDEBUG
  constexpr int kScale = 20;
#else
  constexpr int kScale = 3;
#endif
  Time("matrix", Matrix, kScale * 4);
  Time("sort", Sort, kScale);
  Time("words", Words, kScale);
  Time("bodies", Bodies, kScale * 2);
  Time("calls", Calls, kScale * 2);
  Time("checksums", Checksums, kScale * 4);
  return 0;
}
