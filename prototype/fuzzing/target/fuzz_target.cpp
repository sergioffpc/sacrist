#include <string>

#include "fuzztest/fuzztest.h"
#include "gtest/gtest.h"
#include "message.h"

void ReadsAnyMessage(const std::string& message) { FirstPayloadByte(message); }
FUZZ_TEST(Message, ReadsAnyMessage);

TEST(Message, ReadsThePayload) { EXPECT_EQ(FirstPayloadByte("FUZZ!"), '!'); }
