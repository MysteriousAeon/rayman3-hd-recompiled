#pragma once

// The rules for the saves of one PlayStation 4 user, without any console function, so that they run in a test on a PC
// (tools/g6p363_ps4_host_test.cpp). r3hd_ps4_savedata.h connects them to libSceSaveData.
//
//   <user folder>/profiles       what the engine reads and writes (its user_data_root)
//   <user folder>/pending_sync   there while `profiles` holds something that the container does not have yet
//   <user folder>/set_aside      what an earlier state was replaced by; never deleted without a newer one
//   <user folder>/container_copy the container as it was before it was made new (rule 7)
//   container: profile/...       the same tree, valid once profile.ok is there
//   container: 5841123F/...      layout of the first builds of the port, read once and then replaced
//
// 1. Every user has a folder of their own. Nothing is ever taken over from another user or from the shared folder of
//    the first builds.
// 2. The container is read once, before the engine starts, into a second folder that takes the place of `profiles` only
//    when it is complete.
// 3. A file in the container is written beside the old one, compared and then renamed. Files that the player deleted go
//    last, and only after everything else has worked.
// 4. What cannot be read is not deleted. A broken container is made new only while there is a complete copy here.
// 5. An error leaves pending_sync in place. The next start then keeps the newer state and puts the other one aside.
// 6. The first layout is moved to its new place, not copied: a container cannot grow, and two copies may not fit in it.
// 7. A container that cannot take a folder or a file is made new, larger, from the complete state here. Before that it is
//    copied to container_copy and compared. Once in a run; pending_sync stays until everything is stored.
// 8. What the title is still writing (.staging, tools/m20_save_commit.h) is not part of the saves.

#include <cerrno>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <filesystem>
#include <memory>
#include <string>
#include <system_error>
#include <utility>
#include <vector>

#if !defined(_WIN32)
#include <unistd.h>
#endif

namespace rex::r3hd_ps4_savestore {

namespace fs = std::filesystem;

inline constexpr const char* kPart = ".r3new";
inline constexpr const char* kStaging = ".staging";

// A test makes a write, or the making of a folder (with this error number), fail with them.
inline bool (*WriteFault)(const fs::path& to) = nullptr;
inline int (*FolderFault)(const fs::path& folder) = nullptr;

struct FileCloser {
  void operator()(std::FILE* f) const {
    if (f) std::fclose(f);
  }
};
using File = std::unique_ptr<std::FILE, FileCloser>;

inline File Open(const fs::path& p, const char* mode) { return File(std::fopen(p.string().c_str(), mode)); }

inline bool There(const fs::path& p) {
  std::error_code ec;
  return fs::exists(p, ec);
}

inline bool SameFile(const fs::path& a, const fs::path& b) {
  File fa = Open(a, "rb"), fb = Open(b, "rb");
  if (!fa || !fb) return false;
  std::vector<char> ba(16384), bb(16384);
  for (;;) {
    const size_t na = std::fread(ba.data(), 1, ba.size(), fa.get()), nb = std::fread(bb.data(), 1, bb.size(), fb.get());
    if (na != nb || std::memcmp(ba.data(), bb.data(), na) != 0) return false;
    if (na < ba.size()) return !std::ferror(fa.get()) && !std::ferror(fb.get());
  }
}

// The step that failed last, with the system's number for the reason, for the log.
inline std::string& Problem() {
  static std::string text;
  return text;
}
// The place has no room, or does not take a new folder or file at all.
inline bool& NoPlace() {
  static bool no_place = false;
  return no_place;
}
inline bool Failed(const char* step, const fs::path& what, int code, bool no_place = false) {
  Problem() = std::string(step) + " " + what.generic_string() + ", error " + std::to_string(code);
#if defined(EDQUOT)
  no_place = no_place || code == EDQUOT;
#endif
  NoPlace() = no_place || code == ENOSPC;
  return false;
}

// With the reason: without it, a full container only shows as "no such file" when the file in the folder is opened.
inline bool MakeFolders(const fs::path& folder) {
  std::error_code ec, other;
  if (const int code = FolderFault ? FolderFault(folder) : 0) {
    ec.assign(code, std::generic_category());
  } else {
    fs::create_directories(folder, ec);
  }
  if (!ec && fs::is_directory(folder, other)) return true;
  fs::path missing = folder;  // the first one that is not there
  while (missing.has_relative_path() && !There(missing.parent_path())) missing = missing.parent_path();
  return Failed("make the folder", missing, ec ? ec.value() : ENOENT, true);
}

// The old file stays until the new one is complete and equal to its source.
inline bool CopyChecked(const fs::path& from, const fs::path& to) {
  std::error_code ec;
  const char* step = "open";
  if (!MakeFolders(to.parent_path())) return false;
  const fs::path part = to.string() + kPart;
  errno = 0;
  bool ok = !(WriteFault && WriteFault(to));
  if (ok) {
    File in = Open(from, "rb");
    if (!in) return Failed("read", from, errno);
    File out = Open(part, "wb");
    ok = out != nullptr;
    if (ok) step = "write";
    std::vector<char> buffer(16384);
    while (ok) {
      const size_t n = std::fread(buffer.data(), 1, buffer.size(), in.get());
      if (n && std::fwrite(buffer.data(), 1, n, out.get()) != n) ok = false;
      if (n < buffer.size()) {
        ok = ok && !std::ferror(in.get());
        break;
      }
    }
    if (ok) ok = std::fflush(out.get()) == 0;
#if !defined(_WIN32)
    // Some file systems have no such call; the comparison below and the unmount tell whether the data are there.
    if (ok) ok = ::fsync(::fileno(out.get())) == 0 || errno == EINVAL || errno == ENOSYS || errno == EOPNOTSUPP;
#endif
    if (out && std::fclose(out.release()) != 0) ok = false;
  }
  int code = ok ? 0 : errno;
  if (ok && !SameFile(from, part)) ok = false, step = "compare", code = errno;
  if (ok) {
    fs::rename(part, to, ec);
    if (ec) ok = false, step = "rename", code = ec.value();
  }
  if (!ok) fs::remove(part, ec);
  return ok || Failed(step, to, code, code == ENOENT);  // its folder is there: the container does not take it
}

// The regular files below `root`, as relative paths. False: the folder could not be read to its end.
inline bool Files(const fs::path& root, std::vector<fs::path>& out) {
  out.clear();
  std::error_code ec;
  if (!fs::exists(root, ec)) return !ec;
  fs::recursive_directory_iterator it(root, ec), end;
  while (!ec && it != end) {
    const bool regular = it->is_regular_file(ec);
    if (ec) break;
    const std::string name = it->path().filename().string();
    if (name == kStaging) it.disable_recursion_pending();
    const size_t part = std::strlen(kPart);
    if (regular && !(name.size() > part && name.compare(name.size() - part, part, kPart) == 0))
      out.push_back(it->path().lexically_relative(root));
    it.increment(ec);
  }
  return !ec;
}

inline bool CopyTree(const fs::path& from, const fs::path& to) {
  std::vector<fs::path> files;
  if (!Files(from, files)) return false;
  for (const fs::path& f : files)
    if (!CopyChecked(from / f, to / f)) return false;
  return true;
}

inline bool SameTree(const fs::path& a, const fs::path& b) {
  std::vector<fs::path> fa, fb;
  if (!Files(a, fa) || !Files(b, fb) || fa.size() != fb.size()) return false;
  for (const fs::path& f : fa)
    if (!SameFile(a / f, b / f)) return false;
  return true;
}

inline bool Touch(const fs::path& p) {
  std::error_code ec;
  fs::create_directories(p.parent_path(), ec);
  File f = Open(p, "wb");
  return f && std::fputc('1', f.get()) == '1' && std::fclose(f.release()) == 0;
}

enum class Mount { kOk, kNotFound, kBroken, kFailed };

// The container of one user on the console.
struct Container {
  virtual ~Container() = default;
  virtual Mount MountRead(fs::path* at) = 0;
  virtual Mount MountWrite(fs::path* at, uint64_t room) = 0;  // makes it when there is none, with room for so many bytes
  virtual bool Unmount() = 0;                                 // false: the console did not take what was written
  virtual bool Delete() = 0;
  virtual void Describe() {}  // title and picture, while it is mounted for writing
};

class Store {
 public:
  enum class State { kNotLoaded, kReady, kBlocked };

  // title_folder: where the engine keeps the title's content below `profiles`, for the first layout.
  Store(fs::path user_folder, fs::path title_folder)
      : folder_(std::move(user_folder)), title_folder_(std::move(title_folder)) {}

  fs::path live() const { return folder_ / "profiles"; }
  fs::path title() const { return live() / title_folder_; }
  State state() const { return state_; }
  bool dirty() const { return dirty_; }
  const std::string& note() const { return note_; }  // what happened last, for the log

  void MarkDirty() {
    if (!dirty_) Touch(folder_ / "pending_sync");
    dirty_ = true;
  }
  void MarkDeleted() {
    deleted_ = true;
    MarkDirty();
  }

  // Once, before the engine opens a file.
  State Load(Container& c) {
    if (state_ != State::kNotLoaded) return state_;
    std::error_code ec;
    const fs::path incoming = folder_ / "profiles.new", previous = folder_ / "profiles.old";
    if (!There(live()) && There(previous)) fs::rename(previous, live(), ec);  // stopped between the two renames below
    fs::remove_all(incoming, ec);
    fs::create_directories(live(), ec);
    if (ec) return Block("the folder of this user cannot be written");
    std::vector<fs::path> files;
    if (!Files(live(), files)) return Block("the local copy cannot be read");
    const bool local = !files.empty(), pending = There(folder_ / "pending_sync") && local;
    fs::path at;
    switch (c.MountRead(&at)) {
      case Mount::kOk: {
        // Without 5841123F the first layout is already at its new place (MoveFirstLayout), and only profile.ok is missing.
        const bool whole = There(at / "profile.ok"), now = whole || (!There(at / "5841123F") && There(at / "profile" / title_folder_));
        bool ok = now ? CopyTree(at / "profile", incoming) : CopyTree(at / "5841123F", incoming / title_folder_);
        if (ok && !whole && There(at / "ds4_speaker.cfg") && !There(incoming / "ds4_speaker.cfg"))
          ok = CopyChecked(at / "ds4_speaker.cfg", incoming / "ds4_speaker.cfg");
        ok = ok && Files(incoming, files);
        c.Unmount();
        if (!ok) {
          fs::remove_all(incoming, ec);
          return Block("the container cannot be read completely; nothing in it is changed");
        }
        if (files.empty()) return Ready("the container is empty", pending || local);
        if (pending) {
          if (!SetAside(incoming)) return Block("the older state cannot be put aside");
          return Ready("the local state is newer and will be stored", true);
        }
        fs::remove_all(previous, ec);
        fs::rename(live(), previous, ec);
        if (ec) return Block("the local folder cannot be renamed");
        fs::rename(incoming, live(), ec);
        if (ec) {
          std::error_code back;
          fs::rename(previous, live(), back);
          return Block("the loaded state cannot take its place");
        }
        // Different without the mark: loaded from a backup, or written in a way that nobody noted.
        if (!local || SameTree(previous, live())) {
          fs::remove_all(previous, ec);
        } else if (!SetAside(previous)) {
          return Block("the former local state cannot be put aside");
        }
        return Ready(whole ? "loaded" : "loaded from the first layout", !whole);
      }
      case Mount::kNotFound:
        if (pending) return Ready("no container; the local state will be stored", true);
        if (local) {  // deleted in the console's own settings
          if (!SetAside(live())) return Block("the local state cannot be put aside");
          fs::create_directories(live(), ec);
        }
        return Ready("no container: a new player", false);
      case Mount::kBroken:
        if (!local) return Block("the container is broken and there is no copy here; it is left as it is");
        return Ready("the container is broken; it will be made new from the local copy", true);
      case Mount::kFailed:
        break;
    }
    return Block("the container cannot be opened");
  }

  // After the title has closed its files. True: everything is in the container.
  bool Sync(Container& c) {
    if (state_ != State::kReady) return Say("not stored: the container was not read at the start; the saves stay in the local folder"), false;
    if (!dirty_) return true;
    std::vector<fs::path> files, there;
    if (!Files(live(), files)) return Say("not stored: the local folder cannot be read"), false;
    if (files.empty() && !deleted_) return Say("nothing to store"), true;
    if (Write(c, files)) return true;
    if (!NoPlace() || files.empty() || renewed_) return false;
    renewed_ = true;
    const std::string first = note_;
    if (!Renew(c)) return Say(first + "; the container stays as it is, its copy failed (" + Problem() + ")"), false;
    const bool ok = Write(c, files);
    Say(note_ + "; the container was made new, its former content is in container_copy. Before: " + first);
    return ok;
  }

 private:
  bool Write(Container& c, const std::vector<fs::path>& files) {
    std::vector<fs::path> there;
    std::error_code ec;
    uint64_t room = 0;  // every file and its folder begin a block of their own (32 KiB)
    for (const fs::path& f : files) {
      const auto size = fs::file_size(live() / f, ec);
      room += (ec ? 0 : uint64_t(size)) + 3 * 32768;
    }
    fs::path at;
    Problem().clear();
    NoPlace() = false;
    Mount m = c.MountWrite(&at, room);
    if (m == Mount::kBroken && !files.empty() && c.Delete()) m = c.MountWrite(&at, room);
    if (m != Mount::kOk) return Say("not stored: the container cannot be opened for writing"), false;
    const fs::path to = at / "profile";
    int written = 0, removed = 0;
    bool ok = true;
    const std::string moved = MoveFirstLayout(at);
    for (const fs::path& f : files) {
      if (SameFile(live() / f, to / f)) continue;
      ok = CopyChecked(live() / f, to / f);
      if (!ok) break;
      ++written;
    }
    if (ok && !Files(to, there)) ok = Failed("list", to, errno);
    if (ok) {
      for (const fs::path& f : there) {
        if (There(live() / f)) continue;
        fs::remove(to / f, ec);
        if (ec) ok = Failed("remove", to / f, ec.value());
        ++removed;
        for (fs::path d = f.parent_path(); !d.empty() && fs::is_empty(to / d, ec) && !ec && fs::remove(to / d, ec);) d = d.parent_path();
      }
      fs::remove_all(to / title_folder_ / kStaging, ec);  // stored by an earlier version
    }
    if (ok && !There(at / "profile.ok") && !Touch(at / "profile.ok")) ok = Failed("write", at / "profile.ok", errno);
    if (ok) {  // the first layout is complete in the new one now
      fs::remove_all(at / "5841123F", ec);
      fs::remove(at / "ds4_speaker.cfg", ec);
      c.Describe();
    }
    ok = c.Unmount() && ok;
    if (!ok)
      return Say("not stored completely (" + (Problem().empty() ? std::string("the console did not close the container") : Problem()) +
                 ")" + moved + "; tried again at the next save or start"), false;
    fs::remove(folder_ / "pending_sync", ec);
    dirty_ = deleted_ = false;
    Say("stored: " + std::to_string(written) + " written, " + std::to_string(removed) + " removed, " +
        std::to_string(files.size()) + " in all" + moved);
    return true;
  }

  // Rule 7. Nothing is deleted before its copy is complete. Stopped after the deletion, the next start finds no container and
  // pending_sync, and stores the state that is here.
  bool Renew(Container& c) {
    std::error_code ec;
    if (!There(folder_ / "pending_sync") && !Touch(folder_ / "pending_sync")) return Failed("write", folder_ / "pending_sync", errno);
    const fs::path copy = folder_ / "container_copy.new";
    fs::remove_all(copy, ec);
    fs::path at;
    if (c.MountRead(&at) != Mount::kOk) return Failed("open", "the container", 0);
    bool ok = MakeFolders(copy);
    for (const char* part : {"profile", "5841123F"}) ok = ok && CopyTree(at / part, copy / part);
    for (const char* part : {"profile.ok", "ds4_speaker.cfg"})
      if (ok && There(at / part)) ok = CopyChecked(at / part, copy / part);
    c.Unmount();
    if (!ok) return fs::remove_all(copy, ec), false;
    if (!SetAside(copy, "container_copy")) return Failed("rename", copy, 0);
    return c.Delete() || Failed("delete", "the container", 0);
  }
  // A rename needs no space. When it fails, everything is copied beside the first layout as before. The result is for the log.
  std::string MoveFirstLayout(const fs::path& at) {
    const fs::path from = at / "5841123F", to = at / "profile" / title_folder_;
    if (There(at / "profile.ok") || !There(from)) return "";
    std::error_code ec;
    fs::remove_all(to, ec);  // the unfinished copy of an earlier try; the first layout is still whole
    fs::create_directories(to.parent_path(), ec);
    if (!ec) fs::rename(from, to, ec);
    return ec ? "; the first layout could not be moved, error " + std::to_string(ec.value()) : "; the first layout was moved";
  }
  void Say(std::string text) { note_ = std::move(text); }
  State Ready(const char* text, bool dirty) {
    Say(text);
    state_ = State::kReady;
    if (dirty) MarkDirty();
    return state_;
  }
  State Block(const char* text) {
    Say(text);
    return state_ = State::kBlocked;
  }
  // The new one is complete under another name before the old one goes.
  bool SetAside(const fs::path& what, const std::string& name = "set_aside") {
    std::error_code ec;
    const fs::path aside = folder_ / name, old = folder_ / (name + ".old");
    fs::remove_all(old, ec);
    if (There(aside)) {
      fs::rename(aside, old, ec);
      if (ec) return false;
    }
    fs::rename(what, aside, ec);
    if (ec) {
      std::error_code back;
      if (There(old)) fs::rename(old, aside, back);
      return false;
    }
    fs::remove_all(old, ec);
    return true;
  }

  fs::path folder_, title_folder_;
  State state_ = State::kNotLoaded;
  bool dirty_ = false, deleted_ = false, renewed_ = false;
  std::string note_;
};

}  // namespace rex::r3hd_ps4_savestore
