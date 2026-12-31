#include "message.h"

#include <vector>

char FirstPayloadByte(const std::string& message) {
  const std::vector<char> bytes(message.begin(), message.end());
  // One comparison at a time, so that each one is progress the fuzzer can see.
  if (bytes.size() < 4) return 0;
  if (bytes[0] != 'F') return 0;
  if (bytes[1] != 'U') return 0;
  if (bytes[2] != 'Z') return 0;
  if (bytes[3] != 'Z') return 0;
  // PLANTED BUG: reads past the end when the message is only the header.
  return bytes[4];
}
