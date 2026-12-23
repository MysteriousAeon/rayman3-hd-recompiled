// G6-P227: the Help & Options entry on a synthetic page table (no game data). D-454: first by default, last on request.
#include "m2_host/r3hd_settings_menu.h"
#include <cstdio>
#include <map>
#include <string>
#include <vector>
using namespace r3hd_settings_menu;
namespace {
constexpr uint32_t kLow = 0x82BF8F00;
struct Memory {
  std::vector<uint8_t> bytes = std::vector<uint8_t>(kPages + kPageCount * kPageBytes - kLow);
  std::map<uint32_t, uint8_t> other;  // words outside the page table, such as the current page (kCurrentPage)
  uint8_t* At(uint32_t a) { return a < kLow ? &other[a] : &bytes.at(a - kLow); }
  uint32_t Load(uint32_t a) { auto* p = At(a); return uint32_t(p[0]) << 24 | p[1] << 16 | p[2] << 8 | p[3]; }
  void Store(uint32_t a, uint32_t v) { auto* p = At(a); for (int i = 0; i < 4; ++i) p[i] = uint8_t(v >> (24 - 8 * i)); }
  Memory() {
    Store(kHelpIndex, 11);
    const uint32_t at = kPages + 11 * kPageBytes;
    Store(at + kType, 4); Store(at + kVisible, 5); Store(at + kTotal, 5);
    for (uint32_t i = 0; i < 5; ++i) {
      const char text[] = {'I', 't', 'e', 'm', char('0' + i), 0};
      std::memcpy(At(at + kItems + i * kItemBytes), text, sizeof text);
    }
    *At(at + kSkip + 2) = 1;  // the title can hide Save Options (item 2)
  }
  std::string Text(uint32_t at, uint32_t i) { return reinterpret_cast<char*>(At(at + kItems + i * kItemBytes)); }
};
int checks = 0, failures = 0;
void Check(const char* name, bool ok) { ++checks; if (!ok) { ++failures; std::printf("FAIL %s\n", name); } }
}  // namespace
int main() {
  const uint32_t at = kPages + 11 * kPageBytes;
  Memory m;
  const auto before = m.bytes;
  Check("added", AddEntry(m) == nullptr);
  Check("first: the entry, then the title's five in their order",
        m.Text(at, 0) == "PC Settings" && m.Text(at, 1) == "Item0" && m.Text(at, 3) == "Item2" && m.Text(at, 5) == "Item4");
  Check("first: no stale bytes after the entry's label", *m.At(at + kItems + sizeof kLabel) == 0);
  Check("first: the skip bytes moved with their items", *m.At(at + kSkip) == 0 && *m.At(at + kSkip + 3) == 1 &&
                                                         *m.At(at + kSkip + 2) == 0 && *m.At(at + kSkip + 6) == 0);
  Check("counts", m.Load(at + 580) == 6 && m.Load(at + 584) == 6);
  size_t outside = 0;
  for (size_t i = 0; i < m.bytes.size(); ++i) {
    const uint32_t a = kLow + uint32_t(i);
    const bool mine = (a >= at + kItems && a < at + kItems + 6 * kItemBytes) || (a >= at + kSkip && a < at + kSkip + 6) ||
                      (a >= at + 580 && a < at + 588);
    outside += !mine && m.bytes[i] != before[i];
  }
  Check("nothing else is written", outside == 0);
  const auto once = m.bytes;
  Check("a second call changes nothing", std::string(AddEntry(m)) == "item_count" && m.bytes == once);
  // The two places that know an item by number get the title's own number back.
  Check("first: the entry has no title number", OriginalItem(Place::kTop, 0) == kNone);
  Check("first: Controls..Credits are 0..4 again", OriginalItem(Place::kTop, 1) == 0 && OriginalItem(Place::kTop, 5) == 4);
  Check("first: Save Options is shown as item 3", ShownItem(Place::kTop, kSaveOptions) == 3);
  {  // last: the first version's layout, nothing renumbered
    Memory l;
    const auto b = l.bytes;
    Check("last: added", AddEntry(l, Place::kLast) == nullptr && l.Text(at, 0) == "Item0" && l.Text(at, 5) == "PC Settings");
    size_t moved = 0;
    for (size_t i = 0; i < l.bytes.size(); ++i) {
      const uint32_t a = kLow + uint32_t(i);
      moved += !((a >= at + 308 && a < at + 358) || (a >= at + 580 && a < at + 588)) && l.bytes[i] != b[i];
    }
    Check("last: only the sixth text and the counts", moved == 0);
    Check("last: numbers unchanged", OriginalItem(Place::kLast, 5) == kNone && OriginalItem(Place::kLast, 2) == 2 &&
                                         ShownItem(Place::kLast, kSaveOptions) == 2);
  }
  Check("place: first by default, last and off on request",
        PlaceFrom(nullptr) == Place::kTop && PlaceFrom("on") == Place::kTop && PlaceFrom("last") == Place::kLast &&
            PlaceFrom("off") == Place::kOff);
  {  // the A handler runs for the page type; only Help & Options' own cursor is renumbered
    Memory h;
    h.Store(kCurrentPage, 11);
    Check("on the page", OnHelpPage(h));
    h.Store(kCurrentPage, 3);
    Check("another page", !OnHelpPage(h));
  }
  const auto refuse = [&](const char* why, auto change) {
    Memory x; change(x); const auto b = x.bytes; const char* r = AddEntry(x);
    Check(why, r && std::string(r) == why && x.bytes == b);
  };
  refuse("page_index", [](Memory& x) { x.Store(kHelpIndex, 400); });
  refuse("page_type", [&](Memory& x) { x.Store(at + kType, 10); });
  refuse("item_count", [&](Memory& x) { x.Store(at + kTotal, 7); });
  refuse("item_text", [&](Memory& x) { *x.At(at + kItems + 3 * kItemBytes) = 0; });
  Check("on by default", Enabled(nullptr) && Enabled("") && Enabled("on") && !Enabled("off"));
  int opened = 0;
  Check("no page without the app", !opener.Call());
  opener.Set([&] { ++opened; });
  Check("the app opens it", opener.Call() && opened == 1);
  opener.Set(nullptr);
  Check("not after the app is gone", !opener.Call() && opened == 1);
  std::printf("SETTINGS_MENU %s checks=%d failures=%d\n", failures ? "FAIL" : "PASS", checks, failures);
  return failures ? 1 : 0;
}
