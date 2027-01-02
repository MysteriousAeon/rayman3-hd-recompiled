// tools/m2_host/r3hd_enemy_outfits.cpp on a small piece of memory laid out like the title's. The three functions of the title
// are replaced by what matters here: filling an entry, writing the picture into the shared effect, and drawing with it.
#include <cstdio>
#include <string>
#include <vector>

#include "m2_host/r3hd_enemy_outfits.cpp"

namespace {
// Everything lies behind the list, so one block of memory is enough.
constexpr uint32_t kAfter = kList + kEntries * kEntrySize, kPart = kAfter, kMaterial = kAfter + 0x100, kEffect = kAfter + 0x300;
constexpr uint32_t kOther = kAfter + 0x400, kOtherMaterial = kAfter + 0x500, kOtherEffect = kAfter + 0x700, kEnd = kAfter + 0x1000;
std::vector<uint8_t> g_memory(kEnd - kList);
uint8_t* const g_base = g_memory.data() - kList;
uint32_t g_drawn = 0, g_drawnMaterial = 0, g_next = kList;
int g_failed = 0, g_checks = 0;

void Check(const char* what, bool ok) {
  ++g_checks;
  if (!ok) ++g_failed, std::printf("FAIL %s\n", what);
}

void Add(uint32_t entry, uint32_t part, uint32_t material, uint32_t effect, uint32_t picture) {
  Store(g_base, part, material);
  Store(g_base, material + kMaterialPicture, picture);
  PPCContext c{};
  c.r3.u32 = g_next = entry, c.r4.u32 = effect, c.r5.u32 = part;
  sub_821C8BF8(c, g_base);
}

uint32_t Draw(uint32_t entry) {
  PPCContext c{};
  c.r3.u32 = entry;
  sub_821C8E18(c, g_base);
  return g_drawn;
}
}  // namespace

extern "C" void __imp__sub_82207D18(PPCContext& c, uint8_t* base) {
  Store(base, c.r3.u32 + kEntryPart, c.r5.u32);
  Store(base, c.r3.u32 + kEntryEffect, c.r4.u32);
}
extern "C" void __imp__sub_821C8BF8(PPCContext& c, uint8_t* base) {
  if (!g_next) return;  // the list is full
  sub_82207D18(c, base);
  Store(base, c.r4.u32 + kEffectPictures, Load(base, Load(base, c.r5.u32) + kMaterialPicture) + 1);
}
extern "C" void __imp__sub_821C8E18(PPCContext& c, uint8_t* base) {
  g_drawn = Load(base, Load(base, c.r3.u32 + kEntryEffect) + kEffectPictures);
  g_drawnMaterial = Load(base, Load(base, Load(base, c.r3.u32 + kEntryPart)) + kMaterialPicture);
}

int main() {
  const uint32_t a = kList, b = kList + kEntrySize, c = kList + 2 * kEntrySize;
  auto fill = [&] {
    Add(a, kPart, kMaterial, kEffect, 10);
    Add(b, kOther, kOtherMaterial, kOtherEffect, 50);
    Add(c, kPart, kMaterial, kEffect, 20);
  };
  g_live = "";
  fill();
  Check("unset, as with an older settings file: as in the original", Draw(a) == 21 && Draw(c) == 21);
  g_live = "original";
  fill();
  Check("off: both enemies wear the outfit of the last one", Draw(a) == 21 && Draw(c) == 21);
  g_live = "separate";
  Check("on: the first enemy wears his own", Draw(a) == 11 && g_drawnMaterial == 10);
  Check("what the title had is back afterwards", Load(g_base, kEffect + kEffectPictures) == 21 && Load(g_base, kMaterial + kMaterialPicture) == 20);
  Check("the last enemy and another body are as they were", Draw(c) == 21 && Draw(b) == 51);
  // an entry that was given to another body without this code seeing it
  Store(g_base, a + kEntryPart, kOther), Store(g_base, a + kEntryEffect, kOtherEffect);
  Check("an unknown body is left alone", Draw(a) == 51);
  fill();
  g_next = 0;
  PPCContext full{};
  full.r3.u32 = a, full.r4.u32 = kEffect, full.r5.u32 = kPart;
  sub_821C8BF8(full, g_base);
  Check("a full list changes nothing", Draw(a) == 11);
  Check("only the title's own entries count", EntryIndex(kList - kEntrySize) == -1 && EntryIndex(kList + 4) == -1 && EntryIndex(kAfter) == -1 &&
                                                   EntryIndex(kAfter - kEntrySize) == int(kEntries) - 1);
  std::printf("%d checks, %d failed\n", g_checks, g_failed);
  return g_failed != 0;
}
