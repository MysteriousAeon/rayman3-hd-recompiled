// G6-P227 (D-453): "PC Settings" in the title's own Help & Options page. The title builds its menu pages once
// (sub_82105BC0) in a table of 592-byte records: a type, a title, up to ten 50-byte item texts, ten skip bytes (an item
// the cursor passes over), and the visible and total item counts; its cursor, drawing and scrolling follow those
// counts. The entry is written after the title built the page, and only when the page is exactly the known one.
//
// G6-P227 acceptance 4 (D-454, E-728): the entry is the first item, as the maintainer asked: PC Settings, Controls, Audio,
// Save Options, How to Play, Credits. The five texts and their skip bytes move down by one. Only two places of the
// title know an item of this page by number, and both are given the title's own number back (OriginalItem):
// - the A handler (82109064) switches on the cursor: 0 Controls ... 4 Credits, and ignores anything above;
// - sub_82106E20 hides Save Options (its skip byte, item 2) when the title has no storage for it, and moves a cursor
//   that is on it. It is called only by the page-open function sub_82107C50.
// Every other reader is generic: the cursor moves by the counts and the skip bytes, and each page starts at item 0
// (sub_82138AA0), never at a remembered one, so the page now opens on PC Settings. The same page is used by the title
// menu and the pause menu. R3HD_SETTINGS_MENU=off leaves the page as the title made it; R3HD_SETTINGS_MENU=last puts
// the entry after Credits, as the first version did (no remapping then).
#pragma once
#include <cstdint>
#include <cstring>
#include <functional>
#include <mutex>

namespace r3hd_settings_menu {
constexpr uint32_t kPages = 0x82BF8F40, kPageBytes = 592, kPageCount = 28, kHelpIndex = 0x82BF8F30;
constexpr uint32_t kType = 4, kTitle = 8, kItems = 58, kItemBytes = 50, kSkip = 558, kVisible = 580, kTotal = 584;
constexpr uint32_t kHelpType = 4, kTitleItems = 5;  // Controls, Audio, Save Options, How to play, Credits
constexpr uint32_t kCurrentPage = 0x828760EC;       // the page index the title shows now
constexpr uint32_t kSaveOptions = 2;                // the title's number for the item sub_82106E20 hides
constexpr char kLabel[] = "PC Settings";
static_assert(sizeof kLabel <= kItemBytes);

enum class Place { kOff, kTop, kLast };
inline Place PlaceFrom(const char* value) {
  if (value && !std::strcmp(value, "off")) return Place::kOff;
  if (value && !std::strcmp(value, "last")) return Place::kLast;
  return Place::kTop;
}
inline bool Enabled(const char* value) { return PlaceFrom(value) != Place::kOff; }

// The entry's item number on the page, and the title's own number for an item the page shows now (the entry: none).
inline uint32_t EntryItem(Place place) { return place == Place::kTop ? 0 : kTitleItems; }
constexpr uint32_t kNone = 0xFFFFFFFF;
inline uint32_t OriginalItem(Place place, uint32_t shown) {
  if (shown == EntryItem(place)) return kNone;
  return place == Place::kTop ? shown - 1 : shown;
}
inline uint32_t ShownItem(Place place, uint32_t original) { return place == Place::kTop ? original + 1 : original; }

// M: uint32_t Load(uint32_t), void Store(uint32_t, uint32_t), uint8_t* At(uint32_t). Null: added, or why it was not.
template <class M>
const char* AddEntry(M&& m, Place place = Place::kTop) {
  const uint32_t page = m.Load(kHelpIndex);
  if (page >= kPageCount) return "page_index";
  const uint32_t at = kPages + page * kPageBytes;
  if (m.Load(at + kType) != kHelpType) return "page_type";
  if (m.Load(at + kVisible) != kTitleItems || m.Load(at + kTotal) != kTitleItems) return "item_count";
  for (uint32_t i = 0; i < kTitleItems; ++i)
    if (!*m.At(at + kItems + i * kItemBytes)) return "item_text";
  if (place == Place::kTop) {
    // Texts and skip bytes one down, from the last; item 0 becomes the entry and is never skipped.
    std::memmove(m.At(at + kItems + kItemBytes), m.At(at + kItems), kTitleItems * kItemBytes);
    std::memmove(m.At(at + kSkip + 1), m.At(at + kSkip), kTitleItems);
    std::memset(m.At(at + kItems), 0, kItemBytes);
    *m.At(at + kSkip) = 0;
  }
  std::memcpy(m.At(at + kItems + EntryItem(place) * kItemBytes), kLabel, sizeof kLabel);
  m.Store(at + kVisible, kTitleItems + 1);
  m.Store(at + kTotal, kTitleItems + 1);
  return nullptr;
}
// True when the page the title shows now is Help & Options (the A handler runs for every page of its type).
template <class M>
bool OnHelpPage(M&& m) {
  return m.Load(kCurrentPage) == m.Load(kHelpIndex);
}

// The app's way to open the page; called on the guest's menu thread, so it must only post.
struct Opener {
  std::mutex mutex;
  std::function<void()> open;
  void Set(std::function<void()> f) {
    std::lock_guard lock(mutex);
    open = std::move(f);
  }
  bool Call() {
    std::lock_guard lock(mutex);
    if (open) open();
    return bool(open);
  }
};
inline Opener opener;
}  // namespace r3hd_settings_menu
