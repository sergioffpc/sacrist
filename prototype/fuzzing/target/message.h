#pragma once

#include <string>

// Returns the byte after the "FUZZ" header, or 0 if there is no such header.
char FirstPayloadByte(const std::string& message);
