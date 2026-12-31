#pragma once

// DualShock 4 built-in speaker (libSceAudioOut port_type=PadSpk(4), FloatMono(3), 48 kHz)
// 1:1 port of upstream r3hd_ds_speaker.h with FULL RAM pre-decoding:
//   - Voice 0: MJ_Rm_02PowerUp01   (Stream.h00 0x759800, 0x2800 B, 22084 Hz mono,   0x2539548C17FD455D)
//   - Voice 1: OI_WheelFistCan     (Static.hsx 0x27000,  0x9800 B, 22054 Hz stereo, 0xA0EC8EFBB8920117)
//   - Voice 2: RSb_TimerOffAlert01 (Static.hsx 0x1F6000, 0x2000 B, 11025 Hz mono,   0x89E14B998AE79070)
//   - Voice 3: MJ_Rm_02PoweDown01  (Static.hsx 0x2C6000, 0x1000 B, 10997 Hz mono,   0xBE40B703286E972F)
//
// Zero ring buffers, zero underruns, zero interleaving: all 4 clips are decoded ONCE
// from the user's own game data into contiguous 48 kHz mono float arrays in RAM (~1.3 MB).
// When triggered, playback reads straight from RAM via atomic cursors.

#include <algorithm>
#include <array>
#include <atomic>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <vector>

#if defined(__PS4__)
#include <pthread.h>
#include <pthread_np.h>
#include <orbis/UserService.h>
#include <rex/logging.h>
#include <rex/input/ps4/r3hd_ps4_savedata.h>

namespace rex::system {
void FollowServicePriority(int32_t* applied);  // xthread.cpp (same as PS4AudioSystem)
}  // namespace rex::system

extern "C" {
int32_t sceAudioOutInit(void);
int32_t sceAudioOutOpen(int32_t user_id, int32_t type, int32_t index, uint32_t length,
                        uint32_t sample_rate, uint32_t param);
int32_t sceAudioOutClose(int32_t handle);
int32_t sceAudioOutOutput(int32_t handle, const void* buffer);
int32_t sceAudioOutSetVolume(int32_t handle, int32_t flag, int32_t* volume);
}
#endif

namespace rex::r3hd_ps4_padspk {

struct ClipDef {
  const char* name;
  const char* path;
  uint32_t offset;
  uint32_t size;
  uint32_t rate;
  uint64_t fnv;
  uint8_t channels;
};

inline constexpr size_t kNumVoices = 4;
inline constexpr uint32_t kOutRate = 48000u;
inline constexpr uint32_t kOutBlock = 256u;
inline constexpr uint32_t kDecoderStartPadding = 192u;  // upstream xmaframes delay
inline constexpr uint32_t kPacketBytes = 2048u;
inline constexpr float kSpeakerGain = 0.65f;

inline constexpr ClipDef kClips[kNumVoices] = {
    {"MJ_Rm_02PowerUp01", "/data/R3HD/game/GAMEDATAbin/WORLD/SOUND/Stream.h00", 0x759800u, 0x2800u,
     22084u, 0x2539548C17FD455Dull, 1},
    {"OI_WheelFistCan", "/data/R3HD/game/GAMEDATAbin/WORLD/SOUND/Static.hsx", 0x27000u, 0x9800u,
     22054u, 0xA0EC8EFBB8920117ull, 2},
    {"RSb_TimerOffAlert01", "/data/R3HD/game/GAMEDATAbin/WORLD/SOUND/Static.hsx", 0x1F6000u,
     0x2000u, 11025u, 0x89E14B998AE79070ull, 1},
    {"MJ_Rm_02PoweDown01", "/data/R3HD/game/GAMEDATAbin/WORLD/SOUND/Static.hsx", 0x2C6000u, 0x1000u,
     10997u, 0xBE40B703286E972Full, 1},
};

inline uint64_t Fnv1a64(const uint8_t* p, size_t n) {
  uint64_t h = 0xCBF29CE484222325ull;
  for (size_t i = 0; i < n; ++i) {
    h = (h ^ p[i]) * 0x100000001B3ull;
  }
  return h;
}

// Exact upstream r3hd_ds_speaker.h XMA2 frame splitter.
template <typename FrameFn>
inline int SplitXma2(const uint8_t* data, size_t size, FrameFn&& frame) {
  if (!data || size == 0 || size % kPacketBytes) return -1;
  const size_t packets = size / kPacketBytes;
  const size_t payload_bits = (kPacketBytes - 4u) * 8u;
  std::vector<uint8_t> payload;
  payload.reserve(packets * payload_bits / 8u);
  for (size_t p = 0; p < packets; ++p) {
    const uint8_t* h = data + p * kPacketBytes;
    const uint32_t first = ((h[0] & 3u) << 13) | (h[1] << 5) | (h[2] >> 3);
    if ((h[2] & 7u) != 1u || h[3] != 0u || (p == 0 && first != 0u)) return -1;
    payload.insert(payload.end(), h + 4u, h + kPacketBytes);
  }
  const size_t total_bits = payload.size() * 8u;
  auto bit = [&](size_t i) { return (payload[i >> 3] >> (7u - (i & 7u))) & 1u; };
  std::vector<uint8_t> buf;
  int count = 0;
  for (size_t p = 0; p < packets; ++p) {
    const uint8_t* h = data + p * kPacketBytes;
    const uint32_t begins = h[0] >> 2;
    size_t pos = p * payload_bits + (((h[0] & 3u) << 13) | (h[1] << 5) | (h[2] >> 3));
    for (uint32_t f = 0; f < begins; ++f) {
      if (pos + 15u > total_bits) return -1;
      uint32_t length = 0;
      for (int i = 0; i < 15; ++i) length = (length << 1) | bit(pos + i);
      if (length == 0x7FFFu || length < 15u || pos + length > total_bits) return -1;
      const size_t bytes = 1u + (length + 7u) / 8u;
      buf.assign(bytes, 0);
      for (uint32_t i = 0; i < length; ++i) {
        if (bit(pos + i)) buf[1u + (i >> 3)] |= static_cast<uint8_t>(0x80u >> (i & 7u));
      }
      const uint32_t padding_end = static_cast<uint32_t>(bytes * 8u - (8u + length));
      buf[0] = static_cast<uint8_t>((padding_end & 7u) << 2);
      if (!frame(buf.data(), bytes)) return -1;
      pos += length;
      ++count;
    }
  }
  return count;
}

inline std::vector<float> ResampleTo48k(const std::vector<float>& mono, uint32_t in_rate) {
  std::vector<float> out;
  if (mono.size() <= kDecoderStartPadding || in_rate == 0) return out;
  const size_t src_len = mono.size() - kDecoderStartPadding;
  const float* src = mono.data() + kDecoderStartPadding;
  const double step = static_cast<double>(in_rate) / static_cast<double>(kOutRate);
  const size_t out_len = static_cast<size_t>(static_cast<double>(src_len) / step);
  out.reserve(out_len);
  for (double pos = 0.0; pos < static_cast<double>(src_len); pos += step) {
    const size_t i0 = static_cast<size_t>(pos);
    const size_t i1 = std::min(i0 + 1u, src_len - 1u);
    const float frac = static_cast<float>(pos - static_cast<double>(i0));
    const float s = src[i0] + (src[i1] - src[i0]) * frac;
    out.push_back(std::clamp(s * kSpeakerGain, -1.0f, 1.0f));
  }
  return out;
}

struct ClipTrack {
  uint32_t phys = 0;
  uint32_t bits = 0;
  bool muted_tv = false;
};

struct State {
  std::atomic<bool> enabled{true};
  std::atomic<bool> thread_started{false};
  std::atomic<bool> port_ready{false};
  std::atomic<bool> port_failed{false};
  std::atomic<bool> clips_loaded{false};
  int32_t port = -1;

  // Written once during startup before clips_loaded becomes true; read-only thereafter.
  std::array<std::vector<float>, kNumVoices> pcm{};

  // Lock-free playback cursors (zero mutexes on the audio thread!).
  std::array<std::atomic<uint32_t>, kNumVoices> pos{};
  std::array<std::atomic<bool>, kNumVoices> playing{};
  std::array<ClipTrack, 320> tracks{};
};

inline State& GetState() {
  static State s;
  return s;
}

inline constexpr const char* kConfigPath = "/data/R3HD/ds4_speaker.cfg";

inline void LoadConfig() {
#if defined(__PS4__)
  bool spk = true;
  if (rex::r3hd_ps4_savedata::LoadFromNativePS4(&spk)) {
    GetState().enabled.store(spk, std::memory_order_relaxed);
  }
#endif
}

inline void SaveConfig(bool on) {
#if defined(__PS4__)
  rex::r3hd_ps4_savedata::SpeakerEnabledCache().store(on, std::memory_order_release);
  rex::r3hd_ps4_savedata::SyncToNativePS4();
#else
  (void)on;
#endif
}

inline bool IsEnabled() { return GetState().enabled.load(std::memory_order_relaxed); }

inline void SetEnabled(bool on) {
  auto& st = GetState();
  st.enabled.store(on, std::memory_order_relaxed);
  if (!on) {
    for (size_t v = 0; v < kNumVoices; ++v) {
      st.playing[v].store(false, std::memory_order_relaxed);
    }
  }
  SaveConfig(on);
}

// Written by PS4InputDriver::Poll() for edge-triggered actions on Erweiterte Optionen item[3]:
//   0 = none, 1 = toggle (Cross), 2 = force ON (Right), 3 = force OFF (Left)
inline std::atomic<int>& PendingMenuAction() {
  static std::atomic<int> action{0};
  return action;
}

inline void RequestMenuAction(int action) {
  PendingMenuAction().store(action, std::memory_order_release);
}

inline int TakeMenuAction() {
  return PendingMenuAction().exchange(0, std::memory_order_acq_rel);
}

// Updated every frame by OnVdSwap so PS4InputDriver knows if the user is on
// Hilfe und Optionen -> Steuerung -> Erweiterte Optionen (page 16, cursor 3).
inline std::atomic<bool>& OnSpeakerMenuItem() {
  static std::atomic<bool> on_item{false};
  return on_item;
}

inline void PlayTestChime() {
#if defined(__PS4__)
  auto& st = GetState();
  if (!st.enabled.load(std::memory_order_relaxed) ||
      !st.port_ready.load(std::memory_order_relaxed) ||
      !st.clips_loaded.load(std::memory_order_acquire) ||
      st.pcm[0].empty()) {
    return;
  }
  st.pos[0].store(0u, std::memory_order_relaxed);
  st.playing[0].store(true, std::memory_order_release);
#endif
}

inline std::atomic<uint32_t>& GameLanguage() {
  static std::atomic<uint32_t> lang{1u};  // XLanguage::kEnglish
  return lang;
}

inline void SetLanguage(uint32_t xlang) {
  GameLanguage().store(xlang, std::memory_order_relaxed);
}

inline const char* MenuItemLabelForLang(uint32_t xlang) {
  // Exact Ubisoft Rayman 3 HD two-line naming matching "Vertikal-\lumkehrung" / "Horizontal-\lumkehrung".
  // The game draws its own native "An - Aus" state right next to the label from offset +568.
  switch (xlang) {
    case 2:  return "Controller\\lSpeaker";             // Japanese (ASCII-safe font fallback)
    case 3:  return "Controller-\\lLautsprecher";       // German
    case 4:  return "Haut-parleur\\lmanette";           // French
    case 5:  return "Altavoz del\\lmando";              // Spanish
    case 6:  return "Altoparlante\\lcontroller";        // Italian
    case 7:  return "Controller\\lSpeaker";             // Korean (ASCII-safe font fallback)
    case 8:  return "Controller\\lSpeaker";             // Chinese Trad (ASCII-safe font fallback)
    case 9:  return "Altifalante do\\lcomando";         // Portuguese
    case 10: return "Controller\\lSpeaker";             // Chinese Simpl (ASCII-safe font fallback)
    case 11: return "Glosnik\\lkontrolera";             // Polish (ASCII-safe for menu font)
    case 12: return "Controller\\lSpeaker";             // Russian (ASCII-safe font fallback)
    default: return "Controller\\lSpeaker";             // English
  }
}

inline const char* MenuItemLabel(bool german, bool /*enabled*/) {
  const uint32_t lang = GameLanguage().load(std::memory_order_relaxed);
  if (lang == 1u && german) return "Controller-\\lLautsprecher";
  return MenuItemLabelForLang(lang);
}

#if defined(__PS4__)
// Decode all 4 clips into RAM once using caller-provided XMA2 frame decoder callback:
//   bool decode_clip(const ClipDef& def, const std::vector<uint8_t>& raw, std::vector<float>& out_mono)
template <typename DecodeFn>
inline void PreloadClips(DecodeFn&& decode_clip) {
  auto& st = GetState();
  if (st.clips_loaded.load(std::memory_order_acquire)) return;
  size_t ok_count = 0;
  for (size_t v = 0; v < kNumVoices; ++v) {
    const ClipDef& def = kClips[v];
    std::FILE* f = std::fopen(def.path, "rb");
    if (!f) {
      REXLOG_WARN("[PS4-PadSpk] Cannot open '{}'", def.path);
      continue;
    }
    std::vector<uint8_t> raw(def.size);
    const bool read_ok = (std::fseek(f, static_cast<long>(def.offset), SEEK_SET) == 0) &&
                         (std::fread(raw.data(), 1, def.size, f) == def.size);
    std::fclose(f);
    if (!read_ok) {
      REXLOG_WARN("[PS4-PadSpk] Read failed for '{}'", def.name);
      continue;
    }
    const uint64_t h = Fnv1a64(raw.data(), raw.size());
    if (h != def.fnv) {
      REXLOG_WARN("[PS4-PadSpk] Hash mismatch for '{}' got={:016X}", def.name, h);
      continue;
    }
    std::vector<float> mono;
    if (!decode_clip(def, raw, mono) || mono.empty()) {
      REXLOG_WARN("[PS4-PadSpk] Decode failed for '{}'", def.name);
      continue;
    }
    st.pcm[v] = ResampleTo48k(mono, def.rate);
    ++ok_count;
    REXLOG_INFO("[PS4-PadSpk] Preloaded '{}' ({} samples @ 48kHz, {:.2f}s)", def.name,
                st.pcm[v].size(), static_cast<double>(st.pcm[v].size()) / kOutRate);
  }
  if (ok_count > 0) {
    st.clips_loaded.store(true, std::memory_order_release);
  }
}

inline void* SpeakerThreadMain(void*) {
  auto& st = GetState();
  sceAudioOutInit();

  int32_t user_id = 0x10000000;
  OrbisUserServiceLoginUserIdList list;
  std::memset(&list, 0, sizeof(list));
  if (sceUserServiceGetLoginUserIdList(&list) == 0) {
    for (int k = 0; k < ORBIS_USER_SERVICE_MAX_LOGIN_USERS; ++k) {
      if (list.userId[k] != -1) {
        user_id = list.userId[k];
        break;
      }
    }
  }

  constexpr int32_t kPortTypePadSpk = 4;
  constexpr uint32_t kFormatFloatMono = 3;
  const int32_t handle = sceAudioOutOpen(user_id, kPortTypePadSpk, 0, kOutBlock, kOutRate,
                                         kFormatFloatMono);
  if (handle < 0) {
    REXLOG_WARN("[PS4-PadSpk] sceAudioOutOpen(PadSpk) failed user=0x{:08X} rc=0x{:08X}",
                static_cast<uint32_t>(user_id), static_cast<uint32_t>(handle));
    st.port_failed.store(true, std::memory_order_release);
    return nullptr;
  }

  int32_t vol[8] = {32768, 32768, 32768, 32768, 32768, 32768, 32768, 32768};
  sceAudioOutSetVolume(handle, 1, vol);

  st.port = handle;
  st.port_ready.store(true, std::memory_order_release);
  REXLOG_INFO("[PS4-PadSpk] DualShock 4 RAM speaker opened user=0x{:08X} handle=0x{:08X}",
              static_cast<uint32_t>(user_id), static_cast<uint32_t>(handle));

  pthread_set_name_np(pthread_self(), "PS4 PadSpk out");
  int32_t priority_applied = -1;
  alignas(64) std::array<float, kOutBlock> out{};
  for (;;) {
    rex::system::FollowServicePriority(&priority_applied);
    out.fill(0.0f);
    if (st.enabled.load(std::memory_order_relaxed) &&
        st.clips_loaded.load(std::memory_order_acquire)) {
      for (size_t v = 0; v < kNumVoices; ++v) {
        if (!st.playing[v].load(std::memory_order_acquire)) continue;
        const auto& buf = st.pcm[v];
        uint32_t p = st.pos[v].load(std::memory_order_relaxed);
        const uint32_t len = static_cast<uint32_t>(buf.size());
        for (uint32_t i = 0; i < kOutBlock && p < len; ++i, ++p) {
          out[i] += buf[p];
        }
        if (p >= len) {
          st.playing[v].store(false, std::memory_order_release);
        } else {
          st.pos[v].store(p, std::memory_order_relaxed);
        }
      }
      for (size_t i = 0; i < kOutBlock; ++i) {
        out[i] = std::clamp(out[i], -1.0f, 1.0f);
      }
    }
    sceAudioOutOutput(handle, out.data());
  }
  return nullptr;
}

inline void EnsureStarted() {
  auto& st = GetState();
  bool expected = false;
  if (!st.thread_started.compare_exchange_strong(expected, true, std::memory_order_acq_rel)) {
    return;
  }
  LoadConfig();
  pthread_t thr{};
  pthread_attr_t attr{};
  pthread_attr_init(&attr);
  pthread_attr_setstacksize(&attr, 64 * 1024);
  if (pthread_create(&thr, &attr, SpeakerThreadMain, nullptr) == 0) {
    pthread_detach(thr);
  } else {
    st.port_failed.store(true, std::memory_order_release);
  }
  pthread_attr_destroy(&attr);
}
#endif

inline void OnXmaBuffer(uint32_t context_id, uint32_t phys_addr, const uint8_t* buf,
                        uint32_t size, uint32_t read_bits) {
#if defined(__PS4__)
  if (!buf || !phys_addr || context_id >= 320u) return;
  auto& st = GetState();
  ClipTrack& tr = st.tracks[context_id];
  const bool fresh = (phys_addr != tr.phys) || (read_bits < tr.bits);
  tr.phys = phys_addr;
  tr.bits = read_bits;
  if (!fresh) return;

  int matched = -1;
  for (size_t v = 0; v < kNumVoices; ++v) {
    if (size == kClips[v].size && Fnv1a64(buf, size) == kClips[v].fnv) {
      matched = static_cast<int>(v);
      break;
    }
  }

  if (matched >= 0 && st.enabled.load(std::memory_order_relaxed) &&
      st.port_ready.load(std::memory_order_relaxed) &&
      st.clips_loaded.load(std::memory_order_acquire) &&
      !st.pcm[static_cast<size_t>(matched)].empty()) {
    st.pos[static_cast<size_t>(matched)].store(0u, std::memory_order_relaxed);
    st.playing[static_cast<size_t>(matched)].store(true, std::memory_order_release);
    tr.muted_tv = true;
    REXLOG_INFO("[PS4-PadSpk] Trigger '{}' (voice={} ctx={})", kClips[matched].name, matched,
                context_id);
  } else {
    tr.muted_tv = false;
  }
#else
  (void)context_id;
  (void)phys_addr;
  (void)buf;
  (void)size;
  (void)read_bits;
#endif
}

inline bool ShouldMuteTV(uint32_t context_id) {
#if defined(__PS4__)
  if (context_id >= 320u) return false;
  auto& st = GetState();
  return st.enabled.load(std::memory_order_relaxed) && st.tracks[context_id].muted_tv;
#else
  (void)context_id;
  return false;
#endif
}

}  // namespace rex::r3hd_ps4_padspk
