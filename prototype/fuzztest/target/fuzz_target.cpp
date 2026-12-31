#include <algorithm>
#include <string>
#include <vector>

#include "absl/strings/str_cat.h"
#include "absl/strings/str_split.h"
#include "fuzztest/fuzztest.h"
#include "gtest/gtest.h"
#include "re2/re2.h"

void SplitUndoesConcatenation(const std::string& left, const std::string& right) {
  std::vector<std::string> parts =
      absl::StrSplit(absl::StrCat(left, "=", right), absl::MaxSplits('=', 1));
  ASSERT_EQ(parts.size(), 2u);
  EXPECT_EQ(parts[0], left);
  EXPECT_EQ(parts[1], right);
}
FUZZ_TEST(Target, SplitUndoesConcatenation)
    .WithDomains(fuzztest::InRegexp("[a-z]{1,8}"), fuzztest::Arbitrary<std::string>());

// InRegexp is the part of FuzzTest that uses the headers RE2 does not install.
void GeneratesWhatTheRegexpAccepts(const std::string& date) {
  EXPECT_TRUE(RE2::FullMatch(date, R"(\d{4}-\d{2}-\d{2})")) << date;
}
FUZZ_TEST(Target, GeneratesWhatTheRegexpAccepts)
    .WithDomains(fuzztest::InRegexp(R"(\d{4}-\d{2}-\d{2})"));

TEST(Target, OrdinaryTestRunsNextToThem) { EXPECT_EQ(absl::StrCat(1, 2), "12"); }
