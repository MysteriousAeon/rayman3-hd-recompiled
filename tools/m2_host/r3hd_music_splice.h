// G6-P228 (D-457): see r3hd_music_splice.cpp.
#pragma once

#include <cstdint>

namespace r3hd_music_splice {
// Samples before its content at which the sound that is being submitted has to start; 0: at the content.
uint32_t StartHead(uint32_t sound);
}  // namespace r3hd_music_splice
