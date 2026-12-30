// Earlier saves (D-497). The game writes over one file per player name at every level, and the card has no protection against a write that ends
// halfway. At each start the saves are copied to save_history/<time>/ beside the program when they are whole and differ from the newest copy.
// The ten newest stay. To bring one back: copy the folder "user" out of it over the one beside the program.
#pragma once
#include <algorithm>
#include <cstdio>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <iterator>
#include <map>
#include <string>
#include <vector>
#ifdef __SWITCH__
#include <dirent.h>
#include <sys/stat.h>
#include <unistd.h>
#endif

namespace r3hd_saves {
namespace fs = std::filesystem;
using Files = std::map<std::string, std::string>;  // path below "user": bytes

inline Files Read(const fs::path& user) {
  Files out;
  std::error_code e;
  for (fs::recursive_directory_iterator it(user, e), end; !e && it != end; it.increment(e)) {
    if (!it->is_regular_file(e) || it->file_size(e) > (4u << 20)) continue;
    std::ifstream in(it->path(), std::ios::binary);
    out[it->path().lexically_relative(user).generic_string()] = std::string(std::istreambuf_iterator<char>(in), {});
  }
  return out;
}

// Every save has the size and the first letters of this game's saves and its header; at least one save is there.
inline bool Whole(const Files& files) {
  int slots = 0;
  for (const auto& [path, data] : files) {
    const size_t at = path.find("/00000001/");
    if (at == std::string::npos || path.ends_with(".header")) continue;
    const auto header = files.find(path.substr(0, at) + "/Headers/00000001/" + path.substr(path.rfind('/') + 1) + ".header");
    if (data.size() != 510 || data.compare(0, 4, "AAAA") || header == files.end() || header->second.size() != 328) return false;
    ++slots;
  }
  return slots > 0;
}

inline void RemoveTree(const fs::path& path) {
#ifdef __SWITCH__
  struct stat st {};
  if (::stat(path.c_str(), &st) != 0) return;
  if (!S_ISDIR(st.st_mode)) {
    ::unlink(path.c_str());
    return;
  }
  std::vector<std::string> names;
  if (DIR* dir = ::opendir(path.c_str())) {
    while (struct dirent* ent = ::readdir(dir)) {
      if (std::strcmp(ent->d_name, ".") == 0 || std::strcmp(ent->d_name, "..") == 0) continue;
      names.emplace_back(ent->d_name);
    }
    ::closedir(dir);
  }
  for (const auto& name : names) RemoveTree(path / name);
  ::rmdir(path.c_str());
#else
  std::error_code e;
  fs::remove_all(path, e);
#endif
}

// name: the time as YYYYMMDD-HHMMSS. Returns what was done, for the report.
inline std::string Keep(const fs::path& home, const std::string& name, size_t most = 10) {
  std::error_code e;
  const Files now = Read(home / "user");
  if (now.empty()) return "none yet";
  if (!Whole(now)) return "not whole, not copied";
  std::vector<fs::path> kept;
  for (fs::directory_iterator it(home / "save_history", e), end; !e && it != end; it.increment(e))
    if (it->is_directory(e) && it->path().filename().string().size() == 15) kept.push_back(it->path());
  std::sort(kept.begin(), kept.end());
  if (!kept.empty() && Read(kept.back() / "user") == now) return "unchanged";
  const fs::path to = home / "save_history" / name, part = home / "save_history" / "part";
  if (fs::exists(to, e)) return "a copy of this second is there";
  RemoveTree(part);
  for (const auto& [path, data] : now) {
    fs::create_directories((part / "user" / path).parent_path(), e);
    std::ofstream(part / "user" / path, std::ios::binary).write(data.data(), std::streamsize(data.size()));
  }
  if (Read(part / "user") != now) return "could not be copied";
  fs::rename(part, to, e);
  if (e) return "could not be copied";
  for (size_t i = 0; i + most < kept.size() + 1; ++i) RemoveTree(kept[i]);
  return "copied to save_history/" + name;
}
}  // namespace r3hd_saves
