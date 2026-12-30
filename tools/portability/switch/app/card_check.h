// Questions about files that never throw (D-545, E-842). std::filesystem::exists() throws when the answer is an error, and a guest thread has
// nobody to catch it. An error is not "no": nothing is taken for deleted or free to be written over because the card's service did not answer.
#pragma once

#include <chrono>
#include <cstdint>
#include <filesystem>
#include <system_error>
#include <thread>

#include <rex/logging.h>

namespace rex {

// Three questions within a fifth of a second; then "yes", and opening the file reports the error to whoever asked for it.
inline bool R3hdThere(const std::filesystem::path& path) {
  std::error_code error;
  for (int i = 0; i < 3; ++i) {
    if (i) std::this_thread::sleep_for(std::chrono::milliseconds(100));
    const bool there = std::filesystem::exists(path, error);
    if (!error) return there;
  }
  REXLOG_WARN("R3HD the card did not answer for {}: {}", path.string(), error.message());
  return true;
}

inline bool R3hdMakeFolders(const std::filesystem::path& path) {
  std::error_code error;
  const bool made = std::filesystem::create_directories(path, error);
  if (error) REXLOG_WARN("R3HD a folder could not be made: {}: {}", path.string(), error.message());
  return made && !error;
}

// 0 for an error: the callers take that for a file that is too short
inline std::uintmax_t R3hdFileSize(const std::filesystem::path& path) {
  std::error_code error;
  const std::uintmax_t size = std::filesystem::file_size(path, error);
  return error ? 0 : size;
}

}  // namespace rex
