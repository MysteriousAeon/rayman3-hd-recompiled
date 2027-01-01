// Each enemy keeps its own outfit.
//
// Some enemies share one body and one material and differ only in the picture on it. The two kinds of riflemen in the
// Hoodlum Headquarters are like that: their outfits are two "frames" of one animated material. The title selects the
// right frame for every enemy just before it handles that enemy (sub_822F81E8 calls sub_821CAAB8).
//
// Bodies that bend are not drawn at once, though. sub_821C8BF8 puts them into a list and writes the pictures into the
// effect of that part of the body, and sub_821C8E18 draws the list later. All enemies with the same body have the same
// effect, so each one replaces the pictures of the one before, and in the end all of them wear the outfit of the last.
//
// Here the pictures are remembered with the entry of the list and given back while that entry is drawn. This happens
// in the title's own drawing code, so both renderers get the right outfits.
#include <algorithm>
#include <array>
#include <cstdint>
#include <cstring>

#include <rex/ppc/context.h>
#include <rex/r3hd_live.h>

extern "C" void __imp__sub_821C8BF8(PPCContext&, uint8_t*);
extern "C" void __imp__sub_82207D18(PPCContext&, uint8_t*);
extern "C" void __imp__sub_821C8E18(PPCContext&, uint8_t*);

namespace {

// The title's list: a fixed array (the arguments of sub_82207EE0 in sub_821C8BF8).
constexpr uint32_t kList = 0x82A6D0B0, kEntrySize = 2564, kEntries = 100;
constexpr uint32_t kEntryPart = 2468;       // in an entry: the part of the body, which begins with its material
constexpr uint32_t kEntryEffect = 2480;     // in an entry: the effect the part is drawn with
constexpr uint32_t kMaterialPicture = 104;  // in a material: the description of its current picture
constexpr uint32_t kEffectPictures = 4;     // in an effect: the pictures of its four layers (sub_8220B7F8 writes them)

// What an entry is drawn with and the title keeps in a shared place.
struct Shared {
  uint32_t address = 0, value = 0;
};
using Outfit = std::array<Shared, 5>;

Outfit g_outfits[kEntries];  // all of this is used by the title's drawing thread only
int g_filled = -1;           // the entry filled last

bool Enabled() {
  static r3hd_live::Cached<bool> on;
  return on.Get([] { return std::strcmp(r3hd_live::Env("R3HD_ENEMY_OUTFITS").c_str(), "separate") == 0; });
}

uint32_t Load(const uint8_t* base, uint32_t address) {
  uint32_t value;
  std::memcpy(&value, base + address, 4);
  return __builtin_bswap32(value);
}

void Store(uint8_t* base, uint32_t address, uint32_t value) {
  value = __builtin_bswap32(value);
  std::memcpy(base + address, &value, 4);
}

// The place of an entry in the list, or -1 for any other address.
int EntryIndex(uint32_t entry) {
  const uint32_t offset = entry - kList;
  return offset < kEntries * kEntrySize && offset % kEntrySize == 0 ? int(offset / kEntrySize) : -1;
}

// The pictures an entry would be drawn with now.
Outfit Current(const uint8_t* base, int index) {
  const uint32_t entry = kList + uint32_t(index) * kEntrySize, effect = Load(base, entry + kEntryEffect);
  const uint32_t material = Load(base, Load(base, entry + kEntryPart));
  Outfit out;
  for (uint32_t i = 0; i < 4; ++i) out[i].address = effect + kEffectPictures + 4 * i;
  out[4].address = material + kMaterialPicture;
  for (Shared& s : out) s.value = Load(base, s.address);
  return out;
}

void Put(uint8_t* base, const Outfit& outfit) {
  for (const Shared& s : outfit) Store(base, s.address, s.value);
}

}  // namespace

// Fills an entry (r3) of the list.
extern "C" void sub_82207D18(PPCContext& ctx, uint8_t* base) {
  g_filled = EntryIndex(ctx.r3.u32);
  __imp__sub_82207D18(ctx, base);
}

// Puts a part of a body into the list. Returns 0 if it did not.
extern "C" void sub_821C8BF8(PPCContext& ctx, uint8_t* base) {
  g_filled = -1;
  __imp__sub_821C8BF8(ctx, base);
  if (g_filled >= 0) g_outfits[g_filled] = Current(base, g_filled);
}

// Draws an entry (r3) of the list.
extern "C" void sub_821C8E18(PPCContext& ctx, uint8_t* base) {
  const int index = EntryIndex(ctx.r3.u32);
  if (index < 0 || !Enabled()) return __imp__sub_821C8E18(ctx, base);
  const Outfit &own = g_outfits[index], now = Current(base, index);
  const bool same = std::equal(own.begin(), own.end(), now.begin(), [](const Shared& a, const Shared& b) { return a.value == b.value; });
  const bool known = std::equal(own.begin(), own.end(), now.begin(), [](const Shared& a, const Shared& b) { return a.address == b.address; });
  if (same || !known) return __imp__sub_821C8E18(ctx, base);
  Put(base, own);
  __imp__sub_821C8E18(ctx, base);
  Put(base, now);
}
