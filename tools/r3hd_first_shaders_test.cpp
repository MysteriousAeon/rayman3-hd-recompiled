// G6-P291 (D-521): r3hd_first_shaders.h with made-up game files, and the shape of the real table. No game data.
#include "m2_host/r3hd_first_shaders.h"
#include "m2_host/r3hd_first_shaders_table.h"
#include <cstdio>

static int failures = 0, checks = 0;
static void Check(bool ok, const char* what) {
  ++checks;
  if (!ok) { ++failures; std::printf("FAIL %s\n", what); }
}
#ifdef _WIN32
static constexpr bool kWindows = true;
#else
static constexpr bool kWindows = false;
#endif
using Bytes = std::vector<uint8_t>;
namespace fs = std::filesystem;
static Bytes Read(const fs::path& p) { Bytes b; r3hd_first::ReadAll(p, b); return b; }

int main() {
  using namespace r3hd_first;
  const fs::path root = fs::temp_directory_path() / "r3hd_first_shaders_test";
  std::error_code e;
  fs::remove_all(root, e);
  const fs::path game = root / "game", store = root / "cache/shaders/shareable";
  fs::create_directories(game);
  Bytes file(64), image(32);
  for (size_t i = 0; i < file.size(); ++i) file[i] = uint8_t(i);
  for (size_t i = 0; i < image.size(); ++i) image[i] = uint8_t(200 + i);
  Check(Replace(game / "a.bin", file), "game file");
  const Source sources[] = {{"a.bin", 0, 64, Fnv(file.data(), 64)}, {nullptr, 0x82001000, 32, Fnv(image.data(), 32)}};
  const Patch patches[] = {{1, 0xAABBCCDDu}};
  const Shader shaders[] = {{11, 1, 0, 3, 4, 0, 0}, {22, 0, 0, 20, 3, 0, 1}, {33, 0, 1, 8, 2, 1, 0}, {44, 0, 0, 60, 2, 1, 0}};
  Bytes records;
  const uint64_t pipes[4][4] = {{1, 22, 7, 11}, {2, 33, 7, 0}, {3, 22, 7, 99}, {4, 99, 7, 11}};  // the last two need an unknown shader
  for (auto& p : pipes) for (uint64_t v : p) Put(records, v);
  const Pipelines lists[] = {{"rtv.d3d12.xpso", {1, 2, 3}, 32, records.data(), 4}};
  const Table table{sources, 2, shaders, 4, patches, lists, 1};
  uint32_t asked = 0;
  const auto mem = [&](uint32_t address, uint32_t size) { asked = address; return size == 32 ? image.data() : nullptr; };

  auto r = Complete(table, store, "T", game, mem);
  Check(r.shaders == 3 && r.pipelines == 2 && !std::strcmp(r.note, "ok") && asked == 0x82001000, "first time: three shaders (one lies outside its file), two pipelines");
  Bytes want;
  Put(want, kShaderHeader);
  const auto shader = [&](uint64_t h, uint32_t n, Bytes code) { Put(want, h); Put(want, n); want.insert(want.end(), code.begin(), code.end()); };
  shader(11, 4u | 1u << 31, Bytes(file.begin() + 3, file.begin() + 19));
  Bytes patched(file.begin() + 20, file.begin() + 32);
  std::memcpy(&patched[4], &patches[0].value, 4);
  shader(22, 3, patched);
  shader(33, 2, Bytes(image.begin() + 8, image.begin() + 16));
  Check(Read(store / "T.xsh") == want, "the storage, byte for byte");
  Bytes pw;
  Put(pw, lists[0].header);
  pw.insert(pw.end(), records.begin(), records.begin() + 64);
  Check(Read(store / "T.rtv.d3d12.xpso") == pw, "the pipelines, byte for byte");

  r = Complete(table, store, "T", game, mem);
  Check(!r.shaders && !r.pipelines && Read(store / "T.xsh") == want && Read(store / "T.rtv.d3d12.xpso") == pw, "second time: nothing to add, nothing written");

  Bytes own;  // a player's storage with one known and one unknown shader keeps both, in place
  Put(own, kShaderHeader);
  const Bytes foreign{9, 9, 9, 9};
  Put(own, uint64_t(77)); Put(own, uint32_t(1)); own.insert(own.end(), foreign.begin(), foreign.end());
  own.insert(own.end(), want.begin() + 8, want.begin() + 8 + 12 + 16);
  Replace(store / "T.xsh", own);
  r = Complete(table, store, "T", game, mem);
  const Bytes merged = Read(store / "T.xsh");
  Check(r.shaders == 2 && merged.size() == want.size() + 16 && std::equal(own.begin(), own.end(), merged.begin()), "a used storage is only added to");

  Bytes cut(own.begin(), own.end() - 2);
  Replace(store / "T.xsh", cut);
  r = Complete(table, store, "T", game, mem);
  Check(!r.shaders && !r.pipelines && Read(store / "T.xsh") == cut, "a storage that ends in the middle is left to the renderer");
  Bytes other = own; other[4] ^= 1;
  Replace(store / "T.xsh", other);
  Check(!Complete(table, store, "T", game, mem).shaders && Read(store / "T.xsh") == other, "another version is left alone");

  fs::remove_all(store, e);
  file[63] ^= 1;
  Replace(game / "a.bin", file);
  r = Complete(table, store, "T", game, mem);
  Check(r.shaders == 1 && r.pipelines == 1 && std::strcmp(r.note, "ok"), "a changed game file gives no shader; the program's own one stays usable");
  fs::remove_all(store, e);
  r = Complete(table, store, "T", root / "nowhere", nullptr);
  Check(!r.shaders && !r.pipelines && !fs::exists(store), "no game files: nothing is written");
  fs::remove_all(root, e);

  uint32_t at = 0;
  bool good = kTable.shader_count > 50;
  for (uint32_t i = 0; i < kTable.shader_count; ++i) {
    const Shader& s = kTable.shaders[i];
    good = good && s.patch == at && s.patches * 2 <= s.words && s.offset + s.words * 4u <= kTable.sources[s.source].size;
    at += s.patches;
  }
  Check(good && at == sizeof(kPatches) / sizeof(kPatches[0]), "the real table: places inside their files, no shader mostly in the table");
  for (uint32_t i = 0; i < kTable.pipelines_count; ++i)
    good = good && kTable.pipelines[i].record == (std::strstr(kTable.pipelines[i].suffix, "d3d12") ? 72u : kWindows ? 68u : 66u) && kTable.pipelines[i].count;
  Check(good && kTable.pipelines_count == (kWindows ? 2u : 1u), "the real table: the renderers of this system, records as its compiler packs them");
  std::printf("r3hd_first_shaders_test: %d checks, %d failures\n", checks, failures);
  return failures ? 1 : 0;
}
