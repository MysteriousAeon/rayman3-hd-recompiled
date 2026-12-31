#pragma once

// The achievements of the title as PlayStation trophies. Written by SoftwareRat.
//
// The console's own trophies need a trophy pack inside the package (sce_sys/trophy/trophy00.trp). The project does not
// make or distribute one (D-596), so a package normally has none: the console is not asked then, and the title's
// achievements appear in the port's own notice and list. Their state is stored with the saves of the user.

#include <atomic>
#include <cstdint>
#include <cstdio>
#include <functional>
#include <mutex>

#if defined(__PS4__)
#include <orbis/NpTrophy.h>
#include <orbis/Sysmodule.h>
#include <orbis/UserService.h>
#include <orbis/libkernel.h>
extern "C" void ps4_boot_trace(const char*) __attribute__((weak));
#endif

namespace rex::r3hd_ps4_trophies {

enum class Grade : uint8_t {
  kBronze = 0,
  kSilver = 1,
  kGold = 2,
};

struct TrophyMeta {
  uint32_t x360_id;
  int32_t ps4_trophy_id;  // 0..11 for sceNpTrophyUnlockTrophy
  const char* name;
  const char* description;
  Grade grade;
};

// Complete Rayman 3 HD (5841123F) PlayStation Trophy list.
// Xbox 360 IDs verified 1-to-1 against ArcadeInfo.xml & ACH_01..ACH_12.png:
//   1 = ACH_01, 2 = ACH_02, 3 = ACH_03, 4 = ACH_04, 5 = ACH_05, 6 = ACH_06,
//   8 = ACH_07, 9 = ACH_08, 10 = ACH_09, 11 = ACH_10, 12 = ACH_11, 15 = ACH_12.
inline constexpr TrophyMeta kTrophies[12] = {
    {1, 0, "Where is my Andy?", "Complete all the chapters.", Grade::kBronze},
    {2, 1, "Perfection needs no arms", "Complete every chapter with a perfect score.", Grade::kGold},
    {3, 2, "Hero of the Teensies", "Save every Teensie in the game.", Grade::kBronze},
    {4, 3, "Pest control", "Find and get the bonus score of every Matuvu.", Grade::kSilver},
    {5, 4, "Flower power", "Find and get the bonus score of every Tribelle.", Grade::kSilver},
    {6, 5, "Green's so in", "Get all the Green Jewels.", Grade::kSilver},
    {8, 6, "Coin-op gamer", "Unlock and play all the arcade games.", Grade::kBronze},
    {9, 7, "Hands on the prize", "Retrieve Rayman's hands from Globox.", Grade::kBronze},
    {10, 8, "Taste All the Superpowers", "Collect every superpower.", Grade::kBronze},
    {11, 9, "Patience pays off", "Watch the real ending.", Grade::kBronze},
    {12, 10, "Junior Journalist", "Take your first picture in the game.", Grade::kBronze},
    {15, 11, "Disco Trip Master", "Complete any disco trip without retrying.", Grade::kSilver},
};

inline constexpr size_t kTrophyCount = sizeof(kTrophies) / sizeof(kTrophies[0]);

inline const TrophyMeta* FindById(uint32_t id) {
  for (const auto& t : kTrophies) {
    if (t.x360_id == id) return &t;
  }
  return nullptr;
}

inline Grade GradeForId(uint32_t id) {
  if (const auto* t = FindById(id)) return t->grade;
  return Grade::kBronze;
}

inline const char* GradeName(Grade g, bool german = false) {
  switch (g) {
    case Grade::kGold:
      return "Gold";
    case Grade::kSilver:
      return german ? "Silber" : "Silver";
    case Grade::kBronze:
    default:
      return "Bronze";
  }
}

// Language helper synced from PS4 system language in R3hdApp.
inline std::atomic<bool>& GermanFlag() {
  static std::atomic<bool> flag{false};
  return flag;
}

inline void SetGerman(bool is_german) { GermanFlag().store(is_german, std::memory_order_relaxed); }
inline bool IsGerman() { return GermanFlag().load(std::memory_order_relaxed); }

// The list is open: the game gets no buttons, and L3 + R3 or Circle closes it.
inline std::atomic<bool>& OverlayOpen() {
  static std::atomic<bool> open{false};
  return open;
}

// Callback bridge so XamShowAchievementsUI and L3+R3 on DualShock 4 can open/toggle
// the native PS4 Trophy Collection overlay on the UI thread.
inline std::mutex& CallbackMutex() {
  static std::mutex m;
  return m;
}

inline std::function<void()>& ToggleOverlayCallback() {
  static std::function<void()> cb;
  return cb;
}

inline void SetToggleOverlayCallback(std::function<void()> cb) {
  std::lock_guard<std::mutex> lock(CallbackMutex());
  ToggleOverlayCallback() = std::move(cb);
}

inline void RequestToggleOverlay() {
  std::function<void()> cb;
  {
    std::lock_guard<std::mutex> lock(CallbackMutex());
    cb = ToggleOverlayCallback();
  }
  if (cb) cb();
}

#if defined(__PS4__)
// Official Sony libSceNpTrophy.sprx runtime bridge.
// When valid sce_sys/npbind.dat, sce_sys/nptitle.dat, and sce_sys/trophy/trophy00.trp
// are present in the PKG, unlocks go directly through the PS4 OS trophy subsystem.
// Otherwise, the exact Orbis error code is returned and callers fall back cleanly
// to the in-game PS4 Trophy toast & L3+R3 Trophy Collection overlay.
struct NativeNpTrophy {
  std::mutex mutex;
  bool attempted = false;
  bool ready = false;
  int32_t last_rc = 0;
  const char* last_step = "init";
  int32_t context = -1;
  int32_t handle = -1;

  bool EnsureInitialized() {
    std::lock_guard<std::mutex> lock(mutex);
    if (attempted) return ready;
    attempted = true;
    if (std::FILE* pack = std::fopen("/app0/sce_sys/trophy/trophy00.trp", "rb")) {
      std::fclose(pack);
    } else {
      last_step = "no trophy pack in the package";
      last_rc = -1;
      return false;
    }

    auto trace = [](const char* s, int32_t rc = 0) {
      if (!ps4_boot_trace) return;
      char buf[128];
      std::snprintf(buf, sizeof(buf), "nptrophy: %s (rc=0x%08X)", s, static_cast<uint32_t>(rc));
      ps4_boot_trace(buf);
    };

    last_step = "user_service_init";
    const int32_t us_rc = sceUserServiceInitialize(nullptr);
    if (us_rc != 0 && static_cast<uint32_t>(us_rc) != 0x80960003u) {
      last_rc = us_rc;
      trace("user_service_init failed", us_rc);
      return false;
    }

    last_step = "get_user";
    int32_t user_id = -1;
    const int32_t iu_rc = sceUserServiceGetInitialUser(&user_id);
    if (iu_rc != 0 || user_id < 0) {
      OrbisUserServiceLoginUserIdList users{};
      if (sceUserServiceGetLoginUserIdList(&users) == 0) {
        for (int i = 0; i < ORBIS_USER_SERVICE_MAX_LOGIN_USERS; ++i) {
          if (users.userId[i] != -1) {
            user_id = users.userId[i];
            break;
          }
        }
      }
    }
    if (user_id < 0) {
      last_rc = iu_rc ? iu_rc : -2;
      trace("get_user failed", last_rc);
      return false;
    }

    last_step = "np_internal_load";
    trace("np_common load begin");
    const uint32_t nc_rc = sceSysmoduleLoadModuleInternal(ORBIS_SYSMODULE_INTERNAL_NP_COMMON);
    trace("np_common load end", static_cast<int32_t>(nc_rc));
    trace("np_manager load begin");
    const uint32_t nm_rc = sceSysmoduleLoadModuleInternal(ORBIS_SYSMODULE_INTERNAL_NP_MANAGER);
    trace("np_manager load end", static_cast<int32_t>(nm_rc));

    last_step = "load_sprx";
    char path[128] = {};
    const char* word = sceKernelGetFsSandboxRandomWord();
    std::snprintf(path, sizeof(path), "/%s/common/lib/libSceNpTrophy.sprx", word ? word : "system");
    trace("load_sprx begin");
    const int mod = sceKernelLoadStartModule(path, 0, nullptr, 0, nullptr, nullptr);
    trace("load_sprx end", mod);
    if (mod < 0) {
      last_rc = mod;
      return false;
    }

    last_step = "create_context";
    trace("create_context begin", user_id);
    last_rc = sceNpTrophyCreateContext(&context, user_id, 0, 0);
    trace("create_context end", last_rc);
    if (last_rc < 0) return false;

    last_step = "create_handle";
    trace("create_handle begin");
    last_rc = sceNpTrophyCreateHandle(&handle);
    trace("create_handle end", last_rc);
    if (last_rc < 0) return false;

    last_step = "register_context";
    trace("register_context begin");
    last_rc = sceNpTrophyRegisterContext(context, handle, 0);
    trace("register_context end", last_rc);
    if (last_rc < 0) return false;

    last_step = "ok";
    ready = true;
    return true;
  }

  uint32_t unlocked_mask = 0;  // cached bitmask of unlocked / already-unlocked trophies (0..11)

  int32_t Unlock(int32_t ps4_trophy_id, int32_t* plat_id_out = nullptr) {
    std::lock_guard<std::mutex> lock(mutex);
    if (!ready) return last_rc ? last_rc : -1;
    if (ps4_trophy_id >= 0 && ps4_trophy_id < 32 &&
        (unlocked_mask & (1u << static_cast<uint32_t>(ps4_trophy_id))) != 0) {
      if (plat_id_out) *plat_id_out = -1;
      return static_cast<int32_t>(0x8055160Cu);  // instant cache hit (no 100-150 ms OS stall!)
    }
    int32_t plat_id = -1;
    const int32_t rc = sceNpTrophyUnlockTrophy(context, handle, ps4_trophy_id, &plat_id);
    if ((rc == 0 || static_cast<uint32_t>(rc) == 0x8055160Cu) &&
        ps4_trophy_id >= 0 && ps4_trophy_id < 32) {
      unlocked_mask |= (1u << static_cast<uint32_t>(ps4_trophy_id));
    }
    if (plat_id_out) *plat_id_out = plat_id;
    return rc;
  }

  int32_t ShowTrophyList() {
    if (!EnsureInitialized()) return last_rc ? last_rc : -1;
    std::lock_guard<std::mutex> lock(mutex);
    return sceNpTrophyShowTrophyList(context, handle);
  }
};

inline NativeNpTrophy& Native() {
  static NativeNpTrophy n;
  return n;
}
#endif

}  // namespace rex::r3hd_ps4_trophies
