// G6-P239 (D-465): damaged mod plans over synthetic game files. usage: m33_mod_plan_damage_test SEED PLANS
// Every plan is either refused as a whole or gives reads that stay inside the files. Built and run by
// tools/g6p239_damaged_mods_regression.py; with -fsanitize=address it also proves that no byte outside a buffer is used.
#include "m33_mod_overlay.h"
#include <cstdio>
#include <random>
namespace fs = std::filesystem;
static void Put(const fs::path& p, const std::vector<uint8_t>& b) { fs::create_directories(p.parent_path()); std::ofstream(p, std::ios::binary).write((const char*)b.data(), b.size()); }
int main(int argc, char** argv) {
  if (argc < 3) return 2;
  const uint64_t plans = std::strtoull(argv[2], nullptr, 10); std::mt19937_64 rng(std::strtoull(argv[1], nullptr, 10));
  const fs::path d = fs::temp_directory_path() / (std::string("r3hd_plan_damage_") + argv[1]); fs::remove_all(d);
  auto bytes = [&](size_t n) { std::vector<uint8_t> v(n); for (auto& x : v) x = uint8_t(rng()); return v; };
  auto sound = bytes(4096), bank = bytes(900), movie0 = bytes(500), movie1 = bytes(1200), a = bytes(2048), b = bytes(100);
  std::memcpy(movie1.data(), "BIKi", 4);
  const fs::path S = d / "GAMEDATAbin/WORLD/SOUND/Stream.h00", K = d / "GAMEDATAbin/WORLD/SOUND/one.hxx", V = d / "Videos/intro.bik", M = d / "mod/new.bik", A = d / "mod/a.blob", B = d / "mod/b.blob";
  Put(S, sound); Put(K, bank); Put(V, movie0); Put(M, movie1); Put(A, a); Put(B, b);
  char h[64]; auto hx = [&](const uint8_t* p, size_t n) { std::snprintf(h, 64, "%016llx", (unsigned long long)m33mods::Fnv1a(p, n)); return std::string(h); };
  const std::vector<std::string> good = {"R3HD_MOD_PLAN 1", "mod x 1.0", "file 4096 " + S.string(), "grow 0 6144", "file 900 " + K.string(), "file 500 " + V.string(),
    "movie 2 1200 " + m33mods::devtx::Sha256Hex(movie1.data(), movie1.size()) + " x " + M.string(),
    "range 0 4096 2048 " + hx(nullptr, 0) + " " + hx(a.data(), 2048) + " x " + A.string(), "range 1 300 100 " + hx(bank.data() + 300, 100) + " " + hx(b.data(), 100) + " x " + B.string(), "gameplay x", "end 3 2"};
  const fs::path plan = d / "plan.txt"; const char* nums[] = {"0", "1", "18446744073709551615", "18446744073709551616", "-1", "4294967296", "2147483647", "6144", "4095", "abc", "", "0x10", "99999999999999999999999"};
  uint64_t runs = 0, accepted = 0, reads = 0;
  while (runs < plans) {
    auto L = good; const int changes = int(rng() % 4);
    for (int c = 0; c < changes; ++c) {
      const size_t i = rng() % L.size();
      switch (rng() % 7) {
        case 0: L.erase(L.begin() + i); break;
        case 1: L.insert(L.begin() + rng() % (L.size() + 1), L[i]); break;
        case 2: std::swap(L[i], L[rng() % L.size()]); break;
        case 3: if (!L[i].empty()) L[i][rng() % L[i].size()] = char(rng()); break;
        case 4: L[i].resize(rng() % (L[i].size() + 1)); break;
        case 5: { std::istringstream s(L[i]); std::vector<std::string> t; for (std::string x; s >> x;) t.push_back(x); if (t.size() > 1) t[1 + rng() % (t.size() - 1)] = nums[rng() % std::size(nums)];
                  L[i].clear(); for (auto& x : t) L[i] += (L[i].empty() ? "" : " ") + x; break; }
        case 6: L[i] += std::string(rng() % 3 ? 3 : 70000, 'z'); break;
      }
      if (L.empty()) break;
    }
    { std::ofstream f(plan, std::ios::binary); for (auto& l : L) f << l << (rng() % 50 ? "\n" : "\r\n"); }
    m33mods::ResetForTest(); m33mods::Plan p; ++runs; const bool ok = m33mods::Load(plan, p).empty(); accepted += ok;
    if (changes == 0 && !ok) { std::puts("FAIL the good plan is refused"); return 1; }
    for (int k = 0; k < 6; ++k) {   // as HostPathFile::ReadSync
      const fs::path f = k % 3 == 0 ? S : k % 3 == 1 ? K : V; const uint64_t disk = fs::file_size(f), guest = m33mods::GuestSize(f, size_t(disk), nullptr, &plan);
      const uint64_t o = rng() % (guest + 40); const size_t n = 1 + rng() % 3000; std::vector<uint8_t> buf(n, 0xEE); size_t got = 0; bool r = false;
      { std::ifstream s(f, std::ios::binary); s.seekg(std::streamoff(o)); if (o < disk) { s.read((char*)buf.data(), std::streamsize(n)); got = size_t(s.gcount()); r = got > 0; } }
      r = m33mods::ExtendRead(f, o, buf.data(), n, r, &got, nullptr, &plan); if (r) m33mods::AfterRead(f, o, buf.data(), got, &plan);
      if (got > n || (r && o + got > guest)) { std::puts("FAIL a read past the end"); return 1; }
      ++reads;
    }
  }
  std::printf("DAMAGED_PLANS PASS seed=%s plans=%llu accepted=%llu reads=%llu\n", argv[1], (unsigned long long)runs, (unsigned long long)accepted, (unsigned long long)reads); fs::remove_all(d); return 0;
}
