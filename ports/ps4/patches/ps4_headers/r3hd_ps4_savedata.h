#pragma once

// The saves of the active PlayStation 4 user in their own container (libSceSaveData). The rules are in
// r3hd_ps4_savestore.h; here are only the calls of the console. Written by SoftwareRat for the port; load, store and
// error handling changed for the integration (G6-P363).
//
// The container is never open for longer than one copy. Its name and title are those of the first builds, so their saves
// are found.

#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <filesystem>
#include <mutex>
#include <string>
#include <vector>

#include <rex/input/ps4/r3hd_ps4_savestore.h>

#if defined(__PS4__)
#include <orbis/SaveData.h>
#include <orbis/Sysmodule.h>
#include <orbis/SystemService.h>
#include <orbis/UserService.h>
#include <rex/input/ps4/r3hd_ps4_photo.h>
#include <rex/logging.h>
#include <rex/m20_save_commit.h>

namespace rex::r3hd_ps4_savedata {

inline constexpr const char* kSaveDirName = "RAYMAN3SAVE";
inline constexpr const char* kUsersFolder = "/data/R3HD/users";
// Folder of the engine's only profile (src/system/xam/user_profile.cpp) and of the title.
inline constexpr const char* kTitleFolder = "B13EBABEBABEBABE/5841123F";
inline constexpr uint64_t kSaveBlocks = 256u;  // 256 * 32 KiB = 8 MiB (saves + photos + settings); at least
inline constexpr uint32_t kErrParameter = 0x809F0000u;
inline constexpr uint32_t kErrNotFound = 0x809F0008u;
inline constexpr uint32_t kErrBroken = 0x809F000Fu;

// The user who started the program. -1: there is none.
inline int32_t ActiveUser() {
  static const int32_t user = [] {
    sceUserServiceInitialize(nullptr);  // an error means "already done" here; the next call shows a real one
    int32_t id = -1;
    if (sceUserServiceGetInitialUser(&id) == 0 && id >= 0) return id;
    OrbisUserServiceLoginUserIdList list;
    std::memset(&list, 0, sizeof(list));
    if (sceUserServiceGetLoginUserIdList(&list) == 0)
      for (int k = 0; k < ORBIS_USER_SERVICE_MAX_LOGIN_USERS; ++k)
        if (list.userId[k] != -1) return static_cast<int32_t>(list.userId[k]);
    return -1;
  }();
  return user;
}

inline void SaveIconFromPackage(const OrbisSaveDataMountPoint& mp) {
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

inline const char* DefaultSubtitle() {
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
  return "Save Data & Settings";
}

class NativeContainer final : public r3hd_ps4_savestore::Container {
 public:
  explicit NativeContainer(int32_t user) : user_(user) {}

  // Codes of the last calls, for the log.
  uint32_t mount_code = 0, unmount_code = 0;

  bool Initialize() {
    const uint32_t module = static_cast<uint32_t>(sceSysmoduleLoadModuleInternal(ORBIS_SYSMODULE_INTERNAL_SAVE_DATA));
    const uint32_t init = static_cast<uint32_t>(sceSaveDataInitialize3(0));
    mount_code = init;
    (void)module;  // "already loaded" is an error code, too; without the module the next call fails
    return static_cast<int32_t>(init) >= 0 || init == 0x809F0001u || init == 0x809F0002u;
  }

  r3hd_ps4_savestore::Mount MountRead(std::filesystem::path* at) override {
    // Reading needs blocks = 0. Some firmware takes only the older call.
    uint32_t code = Mount2(0, ORBIS_SAVE_DATA_MOUNT_MODE_RDONLY);
    if (code == kErrParameter) {
      OrbisSaveDataMount m;
      std::memset(&m, 0, sizeof(m));
      m.userId = user_;
      m.dirName = kSaveDirName;
      m.mountMode = ORBIS_SAVE_DATA_MOUNT_MODE_RDONLY;
      std::memset(&result_, 0, sizeof(result_));
      code = static_cast<uint32_t>(sceSaveDataMount(&m, reinterpret_cast<OrbisSaveDataMountResult*>(&result_)));
    }
    return Answer(code, at);
  }

  // The size counts only for a new container: twice of what is stored now, so that more photos fit in.
  r3hd_ps4_savestore::Mount MountWrite(std::filesystem::path* at, uint64_t room) override {
    const uint64_t blocks = std::clamp<uint64_t>(room / 32768u * 2u, kSaveBlocks, 8192u);
    uint32_t code = Mount2(blocks, ORBIS_SAVE_DATA_MOUNT_MODE_RDWR | ORBIS_SAVE_DATA_MOUNT_MODE_CREATE2);
    if (code == kErrNotFound)
      code = Mount2(blocks, ORBIS_SAVE_DATA_MOUNT_MODE_RDWR | ORBIS_SAVE_DATA_MOUNT_MODE_CREATE);
    return Answer(code, at);
  }

  bool Unmount() override {
    OrbisSaveDataMountPoint mp = Point();
    unmount_code = static_cast<uint32_t>(sceSaveDataUmount(&mp));
    return static_cast<int32_t>(unmount_code) >= 0;
  }

  bool Delete() override {
    OrbisSaveDataDirName dir = Name();
    OrbisSaveDataDelete del;
    std::memset(&del, 0, sizeof(del));
    del.userId = user_;
    del.dirName = &dir;
    const int32_t rc = sceSaveDataDelete(&del);
    REXLOG_WARN("[PS4-SaveData] container is made new from the local copy, rc=0x{:08X}", static_cast<uint32_t>(rc));
    return rc >= 0;
  }

  void Describe() override {
    OrbisSaveDataMountPoint mp = Point();
    OrbisSaveDataParam param;
    std::memset(&param, 0, sizeof(param));
    std::strncpy(param.title, "Rayman 3 HD", ORBIS_SAVE_DATA_TITLE_MAXSIZE - 1);
    std::strncpy(param.subtitle, DefaultSubtitle(), ORBIS_SAVE_DATA_SUBTITLE_MAXSIZE - 1);
    std::strncpy(param.details, "Rayman 3 HD Recompiled (PS4)", ORBIS_SAVE_DATA_DETAIL_MAXSIZE - 1);
    sceSaveDataSetParam(&mp, ORBIS_SAVE_DATA_PARAM_TYPE_ALL, &param, sizeof(param));
    SaveIconFromPackage(mp);
  }

 private:
  // The console's structures have 64 bytes; those of the open headers are packed.
  struct alignas(8) Request {
    int32_t userId;
    uint32_t pad0;
    const OrbisSaveDataDirName* dirName;
    uint64_t blocks;
    uint32_t mountMode;
    uint8_t reserved[36];
  };
  struct alignas(8) Result {
    char mountPathName[ORBIS_SAVE_DATA_MOUNT_POINT_DATA_MAXSIZE];
    uint64_t requiredBlocks;
    uint32_t progress;
    uint8_t reserved[36];
  };
  static_assert(sizeof(Request) == 64);
  static_assert(sizeof(Result) == 64);

  static OrbisSaveDataDirName Name() {
    OrbisSaveDataDirName dir;
    std::memset(&dir, 0, sizeof(dir));
    std::strncpy(dir.data, kSaveDirName, ORBIS_SAVE_DATA_DIRNAME_DATA_MAXSIZE - 1);
    return dir;
  }

  uint32_t Mount2(uint64_t blocks, uint32_t mode) {
    const OrbisSaveDataDirName dir = Name();
    Request request;
    std::memset(&request, 0, sizeof(request));
    request.userId = user_;
    request.dirName = &dir;
    request.blocks = blocks;
    request.mountMode = mode;
    std::memset(&result_, 0, sizeof(result_));
    return static_cast<uint32_t>(sceSaveDataMount2(reinterpret_cast<const OrbisSaveDataMount2*>(&request),
                                                   reinterpret_cast<OrbisSaveDataMountResult*>(&result_)));
  }

  OrbisSaveDataMountPoint Point() const {
    OrbisSaveDataMountPoint mp;
    std::memset(&mp, 0, sizeof(mp));
    std::strncpy(mp.data, result_.mountPathName, ORBIS_SAVE_DATA_MOUNT_POINT_DATA_MAXSIZE - 1);
    return mp;
  }

  r3hd_ps4_savestore::Mount Answer(uint32_t code, std::filesystem::path* at) {
    using r3hd_ps4_savestore::Mount;
    mount_code = code;
    if (static_cast<int32_t>(code) >= 0) {
      *at = result_.mountPathName;
      return Mount::kOk;
    }
    return code == kErrNotFound ? Mount::kNotFound : code == kErrBroken ? Mount::kBroken : Mount::kFailed;
  }

  int32_t user_;
  Result result_{};
};

struct Saves {
  std::mutex mutex;
  NativeContainer container{ActiveUser()};
  r3hd_ps4_savestore::Store store{Folder(), kTitleFolder};
  bool usable = false;

  static std::filesystem::path Folder() {
    char name[16];
    std::snprintf(name, sizeof(name), "%08X", static_cast<uint32_t>(ActiveUser()));
    return std::filesystem::path(kUsersFolder) / (ActiveUser() < 0 ? "nobody" : name);
  }
};

inline Saves& Get() {
  static Saves s;
  return s;
}

// The title closed a save that is still in its staging folder (tools/m20_save_commit.h). A photo gets its picture there, so that
// the change of the files stays one step: when the picture cannot be written, nothing is replaced. The note for the container
// comes before the files change.
inline bool BeforeCommit(const m20save::Stage& stage) {
  Saves& s = Get();
  {
    std::lock_guard<std::mutex> lock(s.mutex);
    s.store.MarkDirty();
  }
  using r3hd_ps4_photo::Fill;
  const Fill fill = r3hd_ps4_photo::FillStaged(stage.content);
  if (fill != Fill::kNothing) REXLOG_INFO("[PS4-Photo] new photo: {}", r3hd_ps4_photo::FillName(fill));
  return fill != Fill::kFailed;
}

// Before the runtime starts. The result is the engine's user_data_root, also when the container cannot be used: the
// player can play, and the saves stay in that folder.
inline std::filesystem::path Prepare() {
  Saves& s = Get();
  std::lock_guard<std::mutex> lock(s.mutex);
  m20save::state().before_commit = &BeforeCommit;
  s.usable = ActiveUser() >= 0 && s.container.Initialize();
  std::error_code ec;
  if (s.usable) s.store.Load(s.container);
  std::filesystem::create_directories(s.store.live(), ec);
  return s.store.live();
}

inline void LogPrepared() {  // the log is not open yet in Prepare
  Saves& s = Get();
  std::lock_guard<std::mutex> lock(s.mutex);
  REXLOG_INFO("[PS4-SaveData] user=0x{:08X} usable={} state={}: {} (mount=0x{:08X})", static_cast<uint32_t>(ActiveUser()),
              s.usable, int(s.store.state()), s.store.note(), s.container.mount_code);
}

inline std::filesystem::path RuntimeProfileDir() { return Get().store.title(); }
inline std::filesystem::path SettingFile(const char* name) { return Get().store.live() / name; }

inline void MarkDirty() {
  Saves& s = Get();
  std::lock_guard<std::mutex> lock(s.mutex);
  s.store.MarkDirty();
}

// Every write of the title goes through the engine's file device, which calls this.
inline void NoteWrite(const std::filesystem::path& p) {
  if (p.native().compare(0, std::strlen(kUsersFolder), kUsersFolder) == 0) MarkDirty();
}

inline void MarkDeleted() {
  Saves& s = Get();
  std::lock_guard<std::mutex> lock(s.mutex);
  s.store.MarkDeleted();
}

// Stores what has changed. Only while the title has no save open.
inline bool Sync() {
  Saves& s = Get();
  std::lock_guard<std::mutex> lock(s.mutex);
  if (!s.usable || !s.store.dirty()) return s.usable;
  const bool ok = s.store.Sync(s.container);
  if (ok) {
    REXLOG_INFO("[PS4-SaveData] {}", s.store.note());
  } else {
    REXLOG_ERROR("[PS4-SaveData] {} (mount=0x{:08X} umount=0x{:08X}); the saves are in {}", s.store.note(),
                 s.container.mount_code, s.container.unmount_code, s.store.live().string());
  }
  return ok;
}

}  // namespace rex::r3hd_ps4_savedata
#endif
