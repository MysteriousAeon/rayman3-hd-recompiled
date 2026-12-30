#pragma once
// D-096, D-496: documented Discord RPC v1 over the client's local IPC only: a named pipe on Windows, a socket of the same
// person on Linux and macOS. No Discord SDK binary, no network.
#if defined(__ANDROID__) || defined(__SWITCH__)  // no Discord client a game could reach
namespace r3hd {
class DiscordPresence {
 public:
  DiscordPresence() = default;
  DiscordPresence(const DiscordPresence&) = delete;
  DiscordPresence& operator=(const DiscordPresence&) = delete;
  static bool Enabled() noexcept { return false; }
  void Start() noexcept {}
  void Stop() noexcept {}
};
}  // namespace r3hd
#else
#if defined(_WIN32)
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#else
#include <fcntl.h>
#include <poll.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>
#include <cerrno>
#include <chrono>
#endif
#include <nlohmann/json.hpp>
#include <array>
#include <cstdint>
#include <cstdlib>
#include <ctime>
#include <string>
#include <string_view>
#include <thread>
#include <vector>
#if __has_include(<rex/r3hd_live.h>)
#include <rex/r3hd_live.h>  // G6-P221 (D-450)
#else
#include "../r3hd_live.h"   // the standalone test
#endif

namespace r3hd {
namespace discord_ipc {
inline constexpr int kForever = -1;  // milliseconds

#if defined(_WIN32)
using Prefix = std::wstring;
inline uint32_t ProcessId() { return GetCurrentProcessId(); }

// The request to stop: ends every wait of the worker at once.
class StopSignal {
 public:
  ~StopSignal() { Close(); }
  bool Open() { return (event_ = CreateEventW(nullptr, TRUE, FALSE, nullptr)) != nullptr; }
  void Close() {
    if (event_) CloseHandle(event_);
    event_ = nullptr;
  }
  void Set() { SetEvent(event_); }
  bool Wait(int ms) const { return WaitForSingleObject(event_, DWORD(ms)) == WAIT_OBJECT_0; }
  explicit operator bool() const { return event_ != nullptr; }
  HANDLE handle() const { return event_; }

 private:
  HANDLE event_ = nullptr;
};

inline std::vector<Prefix> Places() { return {L"\\\\?\\pipe\\discord-ipc-"}; }

class Link {
 public:
  explicit Link(const StopSignal& stop) : stop_(stop) {}
  Link(const Link&) = delete;
  Link& operator=(const Link&) = delete;
  ~Link() {
    if (pipe_ != INVALID_HANDLE_VALUE) CloseHandle(pipe_);
  }
  bool Open(const Prefix& prefix, int index) {
    const auto name = prefix + std::to_wstring(index);
    pipe_ = CreateFileW(name.c_str(), GENERIC_READ | GENERIC_WRITE, 0, nullptr, OPEN_EXISTING,
                        FILE_FLAG_OVERLAPPED | SECURITY_SQOS_PRESENT | SECURITY_IDENTIFICATION, nullptr);
    return pipe_ != INVALID_HANDLE_VALUE;
  }
  // Each request is overlapped, interruptible, and bounded. No I/O on a guest/render thread.
  bool Transfer(void* data, uint32_t size, bool write, int timeout, bool stopping) {
    auto* bytes = static_cast<char*>(data);
    const auto deadline = timeout == kForever ? 0 : GetTickCount64() + timeout;
    while (size) {
      Handle event{CreateEventW(nullptr, TRUE, FALSE, nullptr)};
      if (!event.value) return false;
      OVERLAPPED ov{};
      ov.hEvent = event.value;
      DWORD done = 0;
      BOOL ok = write ? WriteFile(pipe_, bytes, size, &done, &ov)
                      : ReadFile(pipe_, bytes, size, &done, &ov);
      if (!ok && GetLastError() == ERROR_IO_PENDING) {
        HANDLE waits[] = {stop_.handle(), event.value};
        DWORD remaining = INFINITE;
        if (timeout != kForever) {
          const auto now = GetTickCount64();
          remaining = now >= deadline ? 0 : static_cast<DWORD>(deadline - now);
        }
        DWORD result = stopping ? WaitForSingleObject(event.value, remaining)
                                : WaitForMultipleObjects(2, waits, FALSE, remaining);
        if (result != (stopping ? WAIT_OBJECT_0 : WAIT_OBJECT_0 + 1)) {
          CancelIoEx(pipe_, &ov);
          GetOverlappedResult(pipe_, &ov, &done, TRUE); // reclaim before stack OVERLAPPED dies
          return false;
        }
        ok = GetOverlappedResult(pipe_, &ov, &done, FALSE);
      }
      if (!ok || !done) return false;
      bytes += done;
      size -= done;
      if (!stopping && stop_.Wait(0)) return false;
    }
    return true;
  }

 private:
  struct Handle {
    HANDLE value;
    ~Handle() { if (value) CloseHandle(value); }
  };
  const StopSignal& stop_;
  HANDLE pipe_ = INVALID_HANDLE_VALUE;
};
#else
using Prefix = std::string;
inline uint32_t ProcessId() { return uint32_t(getpid()); }

class StopSignal {
 public:
  ~StopSignal() { Close(); }
  bool Open() {
    if (pipe(ends_) != 0) {
      ends_[0] = ends_[1] = -1;
      return false;
    }
    for (int end : ends_) fcntl(end, F_SETFD, FD_CLOEXEC);
    return true;
  }
  void Close() {
    for (int& end : ends_) {
      if (end >= 0) close(end);
      end = -1;
    }
  }
  void Set() {  // the byte is never read, so the signal stays
    while (write(ends_[1], "x", 1) < 0 && errno == EINTR) {}
  }
  bool Wait(int ms) const {
    const auto until = std::chrono::steady_clock::now() + std::chrono::milliseconds(ms);
    for (;;) {
      pollfd p{ends_[0], POLLIN, 0};
      const int n = poll(&p, 1, ms);
      if (n >= 0 || errno != EINTR) return n > 0;
      ms = int(std::chrono::duration_cast<std::chrono::milliseconds>(until - std::chrono::steady_clock::now()).count());
      if (ms < 0) ms = 0;
    }
  }
  explicit operator bool() const { return ends_[0] >= 0; }
  int handle() const { return ends_[0]; }

 private:
  int ends_[2] = {-1, -1};
};

// Where a Discord client puts its socket: the person's runtime folder, there also in the folder of a Flatpak or Snap
// client, or a folder for temporary files.
inline std::vector<Prefix> Places() {
  std::vector<Prefix> out;
  const auto add = [&out](const char* folder) {
    if (!folder || folder[0] != '/') return;
    const std::string at = folder;
    for (const char* sub : {"/", "/app/com.discordapp.Discord/", "/app/com.discordapp.DiscordCanary/", "/snap.discord/"}) {
      Prefix place = at + sub + "discord-ipc-";
      bool known = false;
      for (const auto& other : out) known = known || other == place;
      if (!known) out.push_back(std::move(place));
    }
  };
  for (const char* name : {"XDG_RUNTIME_DIR", "TMPDIR", "TMP", "TEMP"}) add(std::getenv(name));
  add("/tmp");
  return out;
}

class Link {
 public:
  explicit Link(const StopSignal& stop) : stop_(stop) {}
  Link(const Link&) = delete;
  Link& operator=(const Link&) = delete;
  ~Link() {
    if (socket_ >= 0) close(socket_);
  }
  bool Open(const Prefix& prefix, int index) {
    const std::string path = prefix + std::to_string(index);
    sockaddr_un at{};
    if (path.size() >= sizeof(at.sun_path)) return false;
    at.sun_family = AF_UNIX;
    path.copy(at.sun_path, path.size());
    socket_ = socket(AF_UNIX, SOCK_STREAM, 0);
    if (socket_ < 0) return false;
    fcntl(socket_, F_SETFD, FD_CLOEXEC);
    fcntl(socket_, F_SETFL, fcntl(socket_, F_GETFL) | O_NONBLOCK);
#ifdef SO_NOSIGPIPE
    const int yes = 1;
    setsockopt(socket_, SOL_SOCKET, SO_NOSIGPIPE, &yes, sizeof(yes));
#endif
    if (connect(socket_, reinterpret_cast<const sockaddr*>(&at), sizeof(at)) == 0 && SamePerson()) return true;
    close(socket_);
    socket_ = -1;
    return false;
  }
  bool Transfer(void* data, uint32_t size, bool write, int timeout, bool stopping) {
    using Clock = std::chrono::steady_clock;
    auto* bytes = static_cast<char*>(data);
    const auto deadline = Clock::now() + std::chrono::milliseconds(timeout == kForever ? 0 : timeout);
    while (size) {
      if (!stopping && stop_.Wait(0)) return false;
#ifdef MSG_NOSIGNAL
      const ssize_t done = write ? send(socket_, bytes, size, MSG_NOSIGNAL) : recv(socket_, bytes, size, 0);
#else
      const ssize_t done = write ? send(socket_, bytes, size, 0) : recv(socket_, bytes, size, 0);
#endif
      if (done > 0) {
        bytes += done;
        size -= uint32_t(done);
        continue;
      }
      if (done == 0) return false;  // the client closed
      if (errno == EINTR) continue;
      if (errno != EAGAIN && errno != EWOULDBLOCK) return false;
      int left = kForever;
      if (timeout != kForever) {
        left = int(std::chrono::duration_cast<std::chrono::milliseconds>(deadline - Clock::now()).count());
        if (left <= 0) return false;
      }
      pollfd waits[] = {{socket_, short(write ? POLLOUT : POLLIN), 0}, {stop_.handle(), POLLIN, 0}};
      const int n = poll(waits, stopping ? 1 : 2, left);
      if (n == 0 || (n < 0 && errno != EINTR)) return false;
    }
    return true;
  }

 private:
  // A folder for temporary files is open to everyone on the computer: only a client of the same person gets an answer.
  bool SamePerson() const {
#if defined(__linux__)
    ucred peer{};
    socklen_t size = sizeof(peer);
    return getsockopt(socket_, SOL_SOCKET, SO_PEERCRED, &peer, &size) == 0 && peer.uid == geteuid();
#else
    uid_t user = 0;
    gid_t group = 0;
    return getpeereid(socket_, &user, &group) == 0 && user == geteuid();
#endif
  }
  const StopSignal& stop_;
  int socket_ = -1;
};
#endif
}  // namespace discord_ipc

class DiscordPresence {
 public:
  DiscordPresence() = default;
  DiscordPresence(const DiscordPresence&) = delete;
  DiscordPresence& operator=(const DiscordPresence&) = delete;
  ~DiscordPresence() { Stop(); }

  static bool Enabled() noexcept {
    const r3hd_live::Value live = r3hd_live::Env("R3HD_DISCORD");  // G6-P221 (D-450)
    const char* preference = live.c_str();
    return !std::getenv("R3HD_NONINTRUSIVE") &&
           (!preference || std::string_view(preference) != "off");
  }
  void Start() noexcept {
    if (Enabled()) StartWorker();
  }
  void Stop() noexcept {
    if (!stop_) return;
    stop_.Set();
    if (worker_.joinable()) worker_.join();
    stop_.Close();
  }

#ifdef R3HD_DISCORD_TEST
  // Test executable only: never connects to the person's Discord client.
  void StartTest(discord_ipc::Prefix prefix, int retry = 50) noexcept {
    if (stop_) return;  // keep repeated test starts from mutating the worker's prefix
    places_ = {std::move(prefix)};
    retry_ = retry;
    StartWorker();
  }
#endif

 private:
  discord_ipc::StopSignal stop_;
  std::thread worker_;
  std::vector<discord_ipc::Prefix> places_;
  int retry_ = 15000;
  std::time_t started_ = 0;

  void StartWorker() noexcept {
    if (stop_ || !stop_.Open()) return;
    started_ = std::time(nullptr);  // once per game session, including reconnects
    try {
      if (places_.empty()) places_ = discord_ipc::Places();
      worker_ = std::thread([this] { try { Run(); } catch (...) {} });
    } catch (...) { stop_.Close(); }
  }
  bool Send(discord_ipc::Link& link, uint32_t opcode, const std::string& payload, bool stopping = false) {
    std::array<uint32_t, 2> header{opcode, static_cast<uint32_t>(payload.size())};
    return link.Transfer(header.data(), 8, true, stopping ? 100 : 2000, stopping) &&
           link.Transfer(const_cast<char*>(payload.data()), header[1], true, stopping ? 100 : 2000, stopping);
  }
  bool Receive(discord_ipc::Link& link, uint32_t& opcode, std::string& payload, int timeout) {
    std::array<uint32_t, 2> header{};
    if (!link.Transfer(header.data(), 8, false, timeout, false) || header[1] > 65536) return false;
    opcode = header[0];
    payload.resize(header[1]);
    return payload.empty() || link.Transfer(payload.data(), header[1], false, 2000, false);
  }
  std::string Activity(bool clear = false) const {
    using nlohmann::json;
    json activity = nullptr;
    if (!clear) activity = {{"type", 0}, {"timestamps", {{"start", started_}}},
                           {"assets", {{"large_image", "rayman3hd"}}}};
    return json{{"cmd", "SET_ACTIVITY"}, {"args", {{"pid", discord_ipc::ProcessId()},
                  {"activity", activity}}}, {"nonce", clear ? "clear" : "session"}}.dump();
  }
  void Session(discord_ipc::Link& link) {
    if (!Send(link, 0, R"({"v":1,"client_id":"1561411727084486686"})")) return;
    uint32_t opcode;
    std::string payload;
    if (!Receive(link, opcode, payload, 3000) || opcode != 1) return;
    auto ready = nlohmann::json::parse(payload, nullptr, false);
    if (!ready.is_object()) return;
    auto event = ready.find("evt");
    if (event == ready.end() || *event != "READY") return;
    if (!Send(link, 1, Activity())) return;
    // An idle connection sleeps in an interruptible read: no frame polling or refresh loop.
    while (Receive(link, opcode, payload, discord_ipc::kForever)) {
      if (opcode == 2) break;
      if (opcode == 3) { if (!Send(link, 4, payload)) break; }
      else if (opcode == 1) {
        auto reply = nlohmann::json::parse(payload, nullptr, false);
        if (!reply.is_object()) break;
        auto evt = reply.find("evt");
        if (evt != reply.end() && *evt == "ERROR") break;
      } else if (opcode != 4) break;
    }
    // Best effort clear, never wait for a reply at shutdown. Closing IPC also ends the session.
    if (stop_.Wait(0)) Send(link, 1, Activity(true), true);
  }
  void Connect() {  // one session with the first client found
    for (const auto& place : places_) {
      for (int index = 0; index < 10; ++index) {
        if (stop_.Wait(0)) return;
        discord_ipc::Link link(stop_);
        if (!link.Open(place, index)) continue;
        Session(link);
        return;
      }
    }
  }
  void Run() {
    do Connect(); while (!stop_.Wait(retry_));
  }
};
}  // namespace r3hd
#endif
