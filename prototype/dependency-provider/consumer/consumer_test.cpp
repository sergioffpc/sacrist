#include <string>
#include <thread>
#include <vector>

#include "absl/container/flat_hash_map.h"
#include "absl/strings/str_split.h"
#include "absl/strings/string_view.h"
#include "gtest/gtest.h"
#include "re2/re2.h"

// Abseil types cross the boundary into RE2, so both must agree on their ABI.
TEST(Consumer, UsesAbseilAndRe2) {
  absl::flat_hash_map<std::string, int> values;
  for (absl::string_view field : absl::StrSplit("a=1,b=22", ',')) {
    std::string key;
    int value = 0;
    ASSERT_TRUE(RE2::FullMatch(field, R"((\w+)=(\d+))", &key, &value));
    values[key] = value;
  }
  EXPECT_EQ(values.size(), 2u);
  EXPECT_EQ(values["b"], 22);
}

TEST(Consumer, GoogleTestIsThreadSafe) {
  EXPECT_EQ(GTEST_IS_THREADSAFE, 1);
}
