#pragma once

// Official PlayStation 4 SaveData storage (libSceSaveData) — strictly per-user.
// Follows PS4 Orbis best practices:
//  1. Proper init: sceUserServiceInitialize -> sceSysmoduleLoadModuleInternal(SAVE_DATA) -> sceSaveDataInitialize3.
//  2. Always uses sceUserServiceGetInitialUser(&userId) for per-user isolation on every mount/delete.
//  3. Never keeps /savedata0 mounted RDWR:
//     - LoadFromNativePS4(): brief RDONLY mount -> hydrate runtime -> immediate sceSaveDataUmount().
//     - SyncToNativePS4():   brief RDWR|CREATE2 mount -> copy + prune deleted files + SaveIcon + SetParam -> immediate sceSaveDataUmount().
//     - Handles 0x809F000F (SCE_SAVE_DATA_ERROR_BROKEN) by deleting & recreating the corrupted volume.
//  4. Embeds icon from /app0/sce_sys/save_data.png (228x128 non-interlaced PNG, <=116 KiB) via sceSaveDataSaveIcon.
//  5. Mirrors both game saves (5841123F/...) and ds4_speaker.cfg inside the user's R3HD_SAVE container.

#include <algorithm>
#include <atomic>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <filesystem>
#include <mutex>
#include <set>
#include <string>
#include <vector>

#if defined(__PS4__)
#include <orbis/SaveData.h>
#include <orbis/Sysmodule.h>
#include <orbis/SystemService.h>
#include <orbis/UserService.h>
#include <rex/logging.h>
#endif

namespace rex::r3hd_ps4_savedata {

inline constexpr const char* kSaveDirName = "RAYMAN3SAVE";
inline constexpr const char* kDefaultDataRoot = "/data/R3HD";
inline std::filesystem::path& RuntimeProfileDirStorage() {
  static std::filesystem::path p;
  return p;
}
inline void SetRuntimeProfileDir(const std::filesystem::path& dir) {
  std::lock_guard<std::mutex> lock(Mutex());
  RuntimeProfileDirStorage() = dir;
}
inline std::filesystem::path RuntimeProfileDir() {
  if (!RuntimeProfileDirStorage().empty()) return RuntimeProfileDirStorage();
  return std::filesystem::path(kDefaultDataRoot) / "profiles" / "default" / "5841123F";
}
inline constexpr uint64_t kSaveBlocks = 256u;  // 256 * 32 KiB = 8 MiB (saves + photos + settings)
inline constexpr uint32_t kErrSysmoduleAlreadyLoaded = 0x805A1002u;
inline constexpr uint32_t kErrSaveDataAlreadyInited1 = 0x809F0001u;
inline constexpr uint32_t kErrSaveDataAlreadyInited2 = 0x809F0002u;
inline constexpr uint32_t kErrSaveDataNotFound = 0x809F0008u;
inline constexpr uint32_t kErrSaveDataBroken = 0x809F000Fu;

inline std::mutex& Mutex() {
  static std::mutex m;
  return m;
}

inline std::atomic<bool>& SpeakerEnabledCache() {
  static std::atomic<bool> s{true};
  return s;
}

inline std::atomic<bool>& SaveDirtyFlag() {
  static std::atomic<bool> s{false};
  return s;
}

inline void MarkDirty() {
  SaveDirtyFlag().store(true, std::memory_order_release);
}

#if defined(__PS4__)
inline bool EnsureInitializedLocked(int32_t& out_user_id) {
  static bool s_inited = false;
  static int32_t s_user_id = -1;
  if (!s_inited) {
    const int32_t urc = sceUserServiceInitialize(nullptr);
    if (urc < 0 && static_cast<uint32_t>(urc) != 0x80960002u &&
        static_cast<uint32_t>(urc) != 0x80960003u) {
      REXLOG_WARN("[PS4-SaveData] sceUserServiceInitialize rc=0x{:08X}", static_cast<uint32_t>(urc));
    }
    const int32_t src = sceSysmoduleLoadModuleInternal(ORBIS_SYSMODULE_INTERNAL_SAVE_DATA);
    if (src < 0 && static_cast<uint32_t>(src) != kErrSysmoduleAlreadyLoaded) {
      REXLOG_WARN("[PS4-SaveData] sceSysmoduleLoadModuleInternal(SAVE_DATA) rc=0x{:08X}",
                  static_cast<uint32_t>(src));
    }
    const int32_t irc = sceSaveDataInitialize3(0);
    if (irc < 0 && static_cast<uint32_t>(irc) != kErrSaveDataAlreadyInited1 &&
        static_cast<uint32_t>(irc) != kErrSaveDataAlreadyInited2) {
      REXLOG_WARN("[PS4-SaveData] sceSaveDataInitialize3 rc=0x{:08X}", static_cast<uint32_t>(irc));
      return false;
    }
    int32_t uid = -1;
    const int32_t grc = sceUserServiceGetInitialUser(&uid);
    if (grc == 0 && uid >= 0) {
      s_user_id = uid;
    } else {
      OrbisUserServiceLoginUserIdList list;
      std::memset(&list, 0, sizeof(list));
      if (sceUserServiceGetLoginUserIdList(&list) == 0) {
        for (int k = 0; k < ORBIS_USER_SERVICE_MAX_LOGIN_USERS; ++k) {
          if (list.userId[k] != -1) {
            s_user_id = list.userId[k];
            break;
          }
        }
      }
      REXLOG_WARN("[PS4-SaveData] sceUserServiceGetInitialUser rc=0x{:08X}, fallback userId=0x{:08X}",
                  static_cast<uint32_t>(grc), static_cast<uint32_t>(s_user_id));
    }
    REXLOG_INFO("[PS4-SaveData] Initialized userId=0x{:08X} (sysmod=0x{:08X} init=0x{:08X})",
                static_cast<uint32_t>(s_user_id), static_cast<uint32_t>(src),
                static_cast<uint32_t>(irc));
    s_inited = true;
  }
  out_user_id = s_user_id;
  return s_user_id >= 0;
}

inline int32_t DeleteVolumeLocked(int32_t user_id) {
  OrbisSaveDataDirName dir;
  std::memset(&dir, 0, sizeof(dir));
  std::strncpy(dir.data, kSaveDirName, ORBIS_SAVE_DATA_DIRNAME_DATA_MAXSIZE - 1);
  OrbisSaveDataDelete del;
  std::memset(&del, 0, sizeof(del));
  del.userId = user_id;
  del.dirName = &dir;
  const int32_t rc = sceSaveDataDelete(&del);
  REXLOG_WARN("[PS4-SaveData] sceSaveDataDelete(user=0x{:08X}, '{}') rc=0x{:08X}",
              static_cast<uint32_t>(user_id), kSaveDirName, static_cast<uint32_t>(rc));
  return rc;
}

inline void CopyFileSafe(const std::filesystem::path& src, const std::filesystem::path& dst) {
  std::error_code ec;
  std::filesystem::create_directories(dst.parent_path(), ec);
  std::FILE* in = std::fopen(src.string().c_str(), "rb");
  if (!in) return;
  std::FILE* out = std::fopen(dst.string().c_str(), "wb");
  if (!out) {
    std::fclose(in);
    return;
  }
  char buf[8192];
  size_t n = 0;
  while ((n = std::fread(buf, 1, sizeof(buf), in)) > 0) {
    std::fwrite(buf, 1, n, out);
  }
  std::fclose(out);
  std::fclose(in);
}

inline void SaveIconFromPackageLocked(const OrbisSaveDataMountPoint& mp) {
  std::FILE* f = std::fopen("/app0/r3hd_save_icon.png", "rb");
  if (!f) f = std::fopen("/app0/sce_sys/save_data.png", "rb");
  if (!f) {
    REXLOG_WARN("[PS4-SaveData] save icon PNG not found in /app0");
    return;
  }
  std::fseek(f, 0, SEEK_END);
  const long sz = std::ftell(f);
  std::fseek(f, 0, SEEK_SET);
  if (sz <= 0 || sz > static_cast<long>(ORBIS_SAVE_DATA_ICON_FILE_MAXSIZE)) {
    REXLOG_WARN("[PS4-SaveData] save_data.png invalid size={} (max={})", sz,
                ORBIS_SAVE_DATA_ICON_FILE_MAXSIZE);
    std::fclose(f);
    return;
  }
  std::vector<uint8_t> png(static_cast<size_t>(sz));
  const size_t rd = std::fread(png.data(), 1, png.size(), f);
  std::fclose(f);
  if (rd != png.size()) return;
  OrbisSaveDataIcon icon;
  std::memset(&icon, 0, sizeof(icon));
  icon.buf = png.data();
  icon.bufSize = png.size();
  icon.dataSize = png.size();
  const int32_t rc = sceSaveDataSaveIcon(&mp, &icon);
  REXLOG_INFO("[PS4-SaveData] sceSaveDataSaveIcon ({} B) rc=0x{:08X}", png.size(),
              static_cast<uint32_t>(rc));
}

// Runtime staging dir is hydrated from the active PS4 user's SaveData on startup.
inline std::filesystem::path ActiveRuntimeProfileDir(int32_t user_id) {
  char buf[96];
  std::snprintf(buf, sizeof(buf), "/data/R3HD/users/%08X/5841123F", static_cast<uint32_t>(user_id));
  return std::filesystem::path(buf);
}

// Hydrate active user's saves + ds4_speaker.cfg via brief RDONLY mount.
inline bool LoadFromNativePS4(bool* out_speaker_enabled = nullptr) {
  std::lock_guard<std::mutex> lock(Mutex());
  int32_t user_id = -1;
  if (!EnsureInitializedLocked(user_id)) return false;

  OrbisSaveDataDirName dir;
  std::memset(&dir, 0, sizeof(dir));
  std::strncpy(dir.data, kSaveDirName, ORBIS_SAVE_DATA_DIRNAME_DATA_MAXSIZE - 1);
  // Real PS4 Orbis structs are 64 bytes (not packed).
  struct alignas(8) Mount2Req {
    int32_t userId;
    uint32_t pad0;
    const OrbisSaveDataDirName* dirName;
    uint64_t blocks;
    uint32_t mountMode;
    uint8_t reserved[36];
  };
  struct alignas(8) MountRes {
    char mountPathName[ORBIS_SAVE_DATA_MOUNT_POINT_DATA_MAXSIZE];
    uint64_t requiredBlocks;
    uint32_t progress;
    uint8_t reserved[36];
  };
  static_assert(sizeof(Mount2Req) == 64);
  static_assert(sizeof(MountRes) == 64);

  Mount2Req mount;
  std::memset(&mount, 0, sizeof(mount));
  mount.userId = user_id;
  mount.dirName = &dir;
  mount.blocks = 0;  // PS4 requires blocks=0 for RDONLY mounts (0x809F0000 otherwise)
  mount.mountMode = ORBIS_SAVE_DATA_MOUNT_MODE_RDONLY;

  MountRes res;
  std::memset(&res, 0, sizeof(res));
  int32_t mrc = sceSaveDataMount2(reinterpret_cast<const OrbisSaveDataMount2*>(&mount),
                                  reinterpret_cast<OrbisSaveDataMountResult*>(&res));
  if (static_cast<uint32_t>(mrc) == 0x809F0000u) {
    OrbisSaveDataMount m1;
    std::memset(&m1, 0, sizeof(m1));
    m1.userId = user_id;
    m1.dirName = kSaveDirName;
    m1.blocks = 0;
    m1.mountMode = ORBIS_SAVE_DATA_MOUNT_MODE_RDONLY;
    std::memset(&res, 0, sizeof(res));
    mrc = sceSaveDataMount(&m1, reinterpret_cast<OrbisSaveDataMountResult*>(&res));
    REXLOG_INFO("[PS4-SaveData] RDONLY Mount1 fallback rc=0x{:08X}", static_cast<uint32_t>(mrc));
  }
  if (mrc < 0) {
    const uint32_t code = static_cast<uint32_t>(mrc);
    if (code == kErrSaveDataNotFound) {
      // Fresh PS4 user: wipe runtime staging dir so another user's saves never leak in.
      const std::filesystem::path dst_prof(RuntimeProfileDir());
      std::error_code wec;
      std::filesystem::remove_all(dst_prof, wec);
      std::filesystem::create_directories(dst_prof, wec);
      SpeakerEnabledCache().store(true, std::memory_order_release);
      if (out_speaker_enabled) *out_speaker_enabled = true;
      REXLOG_INFO("[PS4-SaveData] No existing SaveData for user=0x{:08X} (clean fresh profile)",
                  static_cast<uint32_t>(user_id));
    } else if (code == kErrSaveDataBroken) {
      REXLOG_WARN("[PS4-SaveData] BROKEN SaveData (0x809F000F) for user=0x{:08X} -> deleting",
                  static_cast<uint32_t>(user_id));
      DeleteVolumeLocked(user_id);
    } else {
      REXLOG_WARN("[PS4-SaveData] RDONLY mount failed user=0x{:08X} rc=0x{:08X}",
                  static_cast<uint32_t>(user_id), code);
    }
    return false;
  }

  const std::filesystem::path src_root(res.mountPathName);
  const std::filesystem::path dst_prof(RuntimeProfileDir());
  std::error_code ec;

  // Read ds4_speaker.cfg from the user's SaveData container.
  if (std::FILE* cfg = std::fopen((src_root / "ds4_speaker.cfg").string().c_str(), "rb")) {
    const int ch = std::fgetc(cfg);
    std::fclose(cfg);
    const bool en = (ch != '0');
    SpeakerEnabledCache().store(en, std::memory_order_release);
    if (out_speaker_enabled) *out_speaker_enabled = en;
    REXLOG_INFO("[PS4-SaveData] Loaded ds4_speaker.cfg={} for user=0x{:08X}", en ? 1 : 0,
                static_cast<uint32_t>(user_id));
  }

  // Hydrate saves from the user's SaveData container into the engine's mounted profile dir.
  const std::filesystem::path src_prof = src_root / "5841123F";
  size_t copied = 0;
  if (std::filesystem::exists(src_prof, ec)) {
    std::filesystem::remove_all(dst_prof, ec);
    std::filesystem::create_directories(dst_prof, ec);
    for (const auto& entry : std::filesystem::recursive_directory_iterator(src_prof, ec)) {
      if (ec || !entry.is_regular_file(ec)) continue;
      const auto rel = std::filesystem::relative(entry.path(), src_prof, ec);
      if (ec) continue;
      CopyFileSafe(entry.path(), dst_prof / rel);
      ++copied;
    }
  }

  OrbisSaveDataMountPoint mp;
  std::memset(&mp, 0, sizeof(mp));
  std::strncpy(mp.data, res.mountPathName, ORBIS_SAVE_DATA_MOUNT_POINT_DATA_MAXSIZE - 1);
  const int32_t urc = sceSaveDataUmount(&mp);
  REXLOG_INFO("[PS4-SaveData] Loaded {} save file(s) from user=0x{:08X} '{}' (umount=0x{:08X})",
              copied, static_cast<uint32_t>(user_id), kSaveDirName, static_cast<uint32_t>(urc));
  return true;
}

inline const char* DefaultSubtitle() {
#if defined(__PS4__)
  int32_t lang = 1;
  if (sceSystemServiceParamGetInt(ORBIS_SYSTEM_SERVICE_PARAM_ID_LANG, &lang) == 0) {
    switch (lang) {
      case 0: return "セーブデータと設定";                  // JP
      case 2: return "Données sauvegardées et paramètres";  // FR
      case 3: return "Datos guardados y ajustes";           // ES
      case 4: return "Spielstand & Einstellungen";          // DE
      case 5: return "Dati salvati e impostazioni";         // IT
      case 6: return "Opgeslagen gegevens & instellingen";  // NL
      case 7: return "Dados salvos e configurações";        // PT-PT
      case 8: return "Сохранения и настройки";              // RU
      case 10: return "Zapisane dane i ustawienia";         // PL
      case 17: return "Dados salvos e configurações";       // PT-BR
      case 20: return "Datos guardados y ajustes";          // ES-LATAM
      default: break;
    }
  }
#endif
  return "Save Data & Settings";
}

// Persist saves + deleted-slot pruning + ds4_speaker.cfg + icon + metadata via brief RDWR|CREATE2 mount.
inline bool SyncToNativePS4(const char* subtitle_hint = nullptr) {
  std::lock_guard<std::mutex> lock(Mutex());
  int32_t user_id = -1;
  if (!EnsureInitializedLocked(user_id)) return false;

  OrbisSaveDataDirName dir;
  std::memset(&dir, 0, sizeof(dir));
  std::strncpy(dir.data, kSaveDirName, ORBIS_SAVE_DATA_DIRNAME_DATA_MAXSIZE - 1);
  struct alignas(8) Mount2ReqW {
    int32_t userId;
    uint32_t pad0;
    const OrbisSaveDataDirName* dirName;
    uint64_t blocks;
    uint32_t mountMode;
    uint8_t reserved[36];
  };
  struct alignas(8) MountResW {
    char mountPathName[ORBIS_SAVE_DATA_MOUNT_POINT_DATA_MAXSIZE];
    uint64_t requiredBlocks;
    uint32_t progress;
    uint8_t reserved[36];
  };
  Mount2ReqW mount;
  std::memset(&mount, 0, sizeof(mount));
  mount.userId = user_id;
  mount.dirName = &dir;
  mount.blocks = kSaveBlocks;
  mount.mountMode = ORBIS_SAVE_DATA_MOUNT_MODE_RDWR | ORBIS_SAVE_DATA_MOUNT_MODE_CREATE2;

  MountResW res;
  std::memset(&res, 0, sizeof(res));
  int32_t mrc = sceSaveDataMount2(reinterpret_cast<const OrbisSaveDataMount2*>(&mount),
                                  reinterpret_cast<OrbisSaveDataMountResult*>(&res));
  if (static_cast<uint32_t>(mrc) == kErrSaveDataNotFound) {
    mount.mountMode = ORBIS_SAVE_DATA_MOUNT_MODE_RDWR | ORBIS_SAVE_DATA_MOUNT_MODE_CREATE;
    std::memset(&res, 0, sizeof(res));
    mrc = sceSaveDataMount2(reinterpret_cast<const OrbisSaveDataMount2*>(&mount),
                            reinterpret_cast<OrbisSaveDataMountResult*>(&res));
  }
  if (static_cast<uint32_t>(mrc) == kErrSaveDataBroken) {
    REXLOG_WARN("[PS4-SaveData] BROKEN SaveData (0x809F000F) on write -> deleting & recreating");
    DeleteVolumeLocked(user_id);
    std::memset(&res, 0, sizeof(res));
    mrc = sceSaveDataMount2(reinterpret_cast<const OrbisSaveDataMount2*>(&mount),
                            reinterpret_cast<OrbisSaveDataMountResult*>(&res));
  }
  if (mrc < 0) {
    REXLOG_WARN("[PS4-SaveData] RDWR|CREATE2 mount failed user=0x{:08X} rc=0x{:08X}",
                static_cast<uint32_t>(user_id), static_cast<uint32_t>(mrc));
    return false;
  }

  OrbisSaveDataMountPoint mp;
  std::memset(&mp, 0, sizeof(mp));
  std::strncpy(mp.data, res.mountPathName, ORBIS_SAVE_DATA_MOUNT_POINT_DATA_MAXSIZE - 1);
  const std::filesystem::path dst_root(res.mountPathName);

  // Write ds4_speaker.cfg directly into the user's SaveData container.
  if (std::FILE* cfg = std::fopen((dst_root / "ds4_speaker.cfg").string().c_str(), "wb")) {
    const char ch = SpeakerEnabledCache().load(std::memory_order_acquire) ? '1' : '0';
    std::fputc(ch, cfg);
    std::fclose(cfg);
  }

  // Mirror RuntimeProfileDir() into container AND prune deleted files.
  const std::filesystem::path src_prof(RuntimeProfileDir());
  const std::filesystem::path dst_prof = dst_root / "5841123F";
  std::error_code ec;
  std::set<std::string> live_rel;
  size_t copied = 0;
  if (std::filesystem::exists(src_prof, ec)) {
    for (const auto& entry : std::filesystem::recursive_directory_iterator(src_prof, ec)) {
      if (ec || !entry.is_regular_file(ec)) continue;
      const auto rel = std::filesystem::relative(entry.path(), src_prof, ec);
      if (ec) continue;
      live_rel.insert(rel.string());
      CopyFileSafe(entry.path(), dst_prof / rel);
      ++copied;
    }
  }
  size_t pruned = 0;
  if (std::filesystem::exists(dst_prof, ec)) {
    std::vector<std::filesystem::path> stale;
    for (const auto& entry : std::filesystem::recursive_directory_iterator(dst_prof, ec)) {
      if (ec || !entry.is_regular_file(ec)) continue;
      const auto rel = std::filesystem::relative(entry.path(), dst_prof, ec);
      if (ec) continue;
      if (live_rel.find(rel.string()) == live_rel.end()) stale.push_back(entry.path());
    }
    for (const auto& p : stale) {
      std::filesystem::remove(p, ec);
      ++pruned;
    }
  }

  // Set official PS4 SaveData metadata & icon.
  OrbisSaveDataParam param;
  std::memset(&param, 0, sizeof(param));
  std::strncpy(param.title, "Rayman 3 HD", ORBIS_SAVE_DATA_TITLE_MAXSIZE - 1);
  std::strncpy(param.subtitle, subtitle_hint ? subtitle_hint : DefaultSubtitle(),
               ORBIS_SAVE_DATA_SUBTITLE_MAXSIZE - 1);
  std::strncpy(param.details, "Rayman 3 HD Recompiled (PS4)", ORBIS_SAVE_DATA_DETAIL_MAXSIZE - 1);
  const int32_t prc = sceSaveDataSetParam(&mp, ORBIS_SAVE_DATA_PARAM_TYPE_ALL, &param, sizeof(param));
  SaveIconFromPackageLocked(mp);

  const int32_t urc = sceSaveDataUmount(&mp);
  SaveDirtyFlag().store(false, std::memory_order_release);
  REXLOG_INFO(
      "[PS4-SaveData] Synced user=0x{:08X} copied={} pruned={} setparam=0x{:08X} umount=0x{:08X}",
      static_cast<uint32_t>(user_id), copied, pruned, static_cast<uint32_t>(prc),
      static_cast<uint32_t>(urc));
  return true;
}

inline void MirrorToNativePS4(const char* subtitle_hint = nullptr) {
  SyncToNativePS4(subtitle_hint);
}
#else
inline bool LoadFromNativePS4(bool* = nullptr) { return false; }
inline bool SyncToNativePS4(const char* = nullptr) { return false; }
inline void MirrorToNativePS4(const char* = nullptr) {}
#endif

}  // namespace rex::r3hd_ps4_savedata
