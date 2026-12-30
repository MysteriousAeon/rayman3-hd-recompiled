// The Switch port's memory layer (guest_memory_switch.cpp, the merged and corrected file) over a small model of the console's kernel, on Linux.
// The model keeps what the private emulator did not: page tables. Each 2 MB and each 1 GB of addresses with a mapped page takes one, and when
// TABLES are in use a mapping call fails with 0xCE01, as the kernel does (AllocatePageTable in kern_k_page_table.cpp of Atmosphere).
//   kernel_model TABLES          the layout of commits is the one that ended the first run on a console: small pieces, from the top down (E-841)
#include <sys/mman.h>
#include <unistd.h>

#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <map>
#include <random>
#include <vector>
typedef uint64_t u64;
typedef uint32_t u32;
typedef u32 Result;
typedef u32 Handle;
#define R_FAILED(rc) ((rc) != 0)
#define R_SUCCEEDED(rc) ((rc) == 0)
enum { Perm_None = 0, Perm_R = 1, Perm_Rw = 3 };
struct VirtmemReservation { u64 at, size; };
namespace model {
constexpr u64 kHeap = 1ull << 30, kSpace = 511ull << 30;
int fd;
uint8_t *heap, *space;
u64 heap_used, limit = ~0ull, peak;
std::map<u64, u64> pages;              // address of a page -> its place in the heap
std::map<u64, unsigned> small, large;  // 2 MB and 1 GB of addresses -> mapped pages in it
std::vector<VirtmemReservation*> kept;
std::mt19937_64 dice(26);
void Start() {
  fd = memfd_create("heap", 0);
  if (ftruncate(fd, kHeap)) abort();
  heap = (uint8_t*)mmap(nullptr, kHeap, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
  space = (uint8_t*)mmap(nullptr, kSpace, PROT_NONE, MAP_PRIVATE | MAP_ANONYMOUS | MAP_NORESERVE, -1, 0);
  if (heap == MAP_FAILED || space == MAP_FAILED) abort();
}
u64 Tables() { return small.size() + large.size(); }
Result Map(u64 to, u64 from, u64 size) {  // from: a page of the heap or a mapped one
  std::map<u64, int> s, l;
  for (u64 p = to; p < to + size; p += 4096) {
    if (pages.count(p)) return 0xD401;
    if (!small.count(p >> 21)) s[p >> 21];
    if (!large.count(p >> 30)) l[p >> 30];
  }
  if (Tables() + s.size() + l.size() > limit) return 0xCE01;
  for (u64 p = 0; p < size; p += 4096) {
    const u64 f = from + p, at = f >= (u64)heap && f < (u64)heap + kHeap ? f - (u64)heap : pages.count(f) ? pages[f] : ~0ull;
    if (at == ~0ull) return 0xD401;
    pages[to + p] = at, ++small[(to + p) >> 21], ++large[(to + p) >> 30];
    if (mmap((void*)(to + p), 4096, PROT_READ | PROT_WRITE, MAP_SHARED | MAP_FIXED, fd, at) == MAP_FAILED) abort();
  }
  if (Tables() > peak) peak = Tables();
  return 0;
}
Result Unmap(u64 at, u64 size) {
  for (u64 p = at; p < at + size; p += 4096) if (!pages.count(p)) return 0xD401;
  for (u64 p = at; p < at + size; p += 4096) {
    pages.erase(p);
    if (!--small[p >> 21]) small.erase(p >> 21);
    if (!--large[p >> 30]) large.erase(p >> 30);
  }
  mmap((void*)at, size, PROT_NONE, MAP_PRIVATE | MAP_ANONYMOUS | MAP_NORESERVE | MAP_FIXED, -1, 0);
  return 0;
}
void* Find(u64 size, u64 align) {
  for (;;) {
    const u64 a = ((u64)space + dice() % (kSpace - size - align) + align) & ~(align - 1);
    bool ok = true;
    for (auto* k : kept) ok = ok && (a + size <= k->at || a >= k->at + k->size);
    auto it = pages.lower_bound(a);
    if (ok && (it == pages.end() || it->first >= a + size)) return (void*)a;
  }
}
}  // namespace model
static void* model_memalign(size_t align, size_t size) {
  model::heap_used = (model::heap_used + align - 1) & ~(align - 1);
  void* p = model::heap + model::heap_used;
  model::heap_used += size;
  return model::heap_used > model::kHeap ? nullptr : p;
}
static Handle envGetOwnProcessHandle() { return 1; }
static void virtmemLock() {}
static void virtmemUnlock() {}
static void* virtmemFindAslr(size_t size, size_t align) { return model::Find(size, align < 4096 ? 4096 : align); }
static void* virtmemFindCodeMemory(size_t size, size_t align) { return virtmemFindAslr(size, align); }
static VirtmemReservation* virtmemAddReservation(void* at, size_t size) { return model::kept.emplace_back(new VirtmemReservation{(u64)at, size}); }
static void virtmemRemoveReservation(VirtmemReservation* r) { std::erase(model::kept, r); delete r; }
static Result svcMapProcessCodeMemory(Handle, u64 to, u64 from, u64 size) { return model::Map(to, from, size); }
static Result svcUnmapProcessCodeMemory(Handle, u64 at, u64, u64 size) { return model::Unmap(at, size); }
static Result svcMapProcessMemory(void* to, Handle, u64 from, u64 size) { return model::Map((u64)to, from, size); }
static Result svcUnmapProcessMemory(void* at, Handle, u64, u64 size) { return model::Unmap((u64)at, size); }
static Result svcSetProcessMemoryPermission(Handle, u64 at, u64 size, u32 perm) {
  if (perm == Perm_R) return 0xD401;  // as for a mirror on the console
  return mprotect((void*)at, size, PROT_READ | PROT_WRITE) ? 0xD401 : 0;
}
static Result svcSetMemoryPermission(void* at, u64 size, u32 perm) {
  return mprotect(at, size, perm == Perm_Rw ? PROT_READ | PROT_WRITE : perm == Perm_R ? PROT_READ : PROT_NONE) ? 0xD401 : 0;
}
#define __SWITCH__ 1
#define memalign model_memalign
#define free(p) ((void)(p))
#include LAYER
#undef free

static int failed;
static void Is(bool ok, const char* what) {
  printf("%s %s\n", ok ? "ok  " : "FAIL", what);
  failed += !ok;
}
int main(int argc, char** argv) {
  model::Start();
  model::limit = argc > 1 ? strtoull(argv[1], nullptr, 0) : ~0ull;
  constexpr u64 kPhysicalMemory = 0x100000000ull, kLength = 0x20000000ull;
  uint8_t* base = RexGmInit(kPhysicalMemory + kLength);
  RexGmAddView(base, 0, 0xA0000000ull);
  for (u64 at : {u64(0xA0000000), u64(0xC0000000), u64(0xE0000000), u64(kPhysicalMemory)}) RexGmAddView(base + at, kPhysicalMemory, kLength);
  RexGmCommit(0x40000000, 0x1000000, REX_GM_WRITE);   // some of the title's own heap
  RexGmFaultIn((u64)base + 0x40000000);
  // the title's allocations: 1 to 17 pages, from the top down, with some pages between them
  std::mt19937_64 dice(5);
  u64 at = kPhysicalMemory + 0x1C000000;
  int done = 0, wanted = 2000;
  u64 bytes = 0;
  for (; done < wanted; ++done) {
    const u64 size = (1 + dice() % 17) << 12;
    at -= size + ((dice() % 6) << 12);
    if (!RexGmCommit(at, size, REX_GM_WRITE)) break;
    bytes += size;
    if (done % 5 == 0) RexGmFaultIn((u64)base + 0xA0000000 + at - kPhysicalMemory);
  }
  printf("LAYOUT %d of %d commits, %llu MB asked for, page tables %llu, last result 0x%X\n", done, wanted, (unsigned long long)bytes >> 20,
         (unsigned long long)model::peak, RexGmLastResult());
#ifdef FIXED
  if (done < wanted) {   // the kernel is empty: said, counted, and the rest still works
    unsigned pieces = 0, watched = 0;
    Is(RexGmLastResult() == 0xCE01, "the kernel's answer is passed on");
    Is(R3hdGuestPieces(&pieces, &watched) > 0 && pieces > 0, "it is counted for the report");
    Is(R3hdGuestOutOfRoom(), "the fault handler and the callers see it and end the program");
    const u64 before = model::Tables();
    R3hdGiveReserve();
    Is(before - model::Tables() >= 32, "the reserve gives page tables back for the report and the end");
    Is(R3hdWatchedView() == 1, "a lack of page tables does not switch the watched view off");
    model::limit = ~0ull;
    Is(RexGmCommit(at, 0x1000, REX_GM_WRITE), "the same commit works once there is room");
    return failed != 0;
  }
  // one memory, five views
  const u64 o = kPhysicalMemory + 0x8000000;
  uint8_t *e = base + 0xE0000000 + 0x8000000, *a = base + 0xA0000000 + 0x8000000;
  Is(RexGmCommit(o + 0x3000, 0x2000, REX_GM_WRITE), "a commit inside a piece of 64 KB");
  e[0x3010] = 0x5A;
  Is(RexGmFaultIn((u64)a + 0x3010) && a[0x3010] == 0x5A, "the mirror shows the same memory");
  Is(((uint8_t*)RexGmShadowFor((u64)e + 0x3010))[0] == 0x5A, "so does the back door");
  Is(RexGmProtect(e + 0x3000, 0x1000, REX_GM_READ, nullptr) && e[0x3010] == 0x5A, "a watched page can be read");
  ((uint8_t*)RexGmShadowFor((u64)e + 0x3010))[0] = 0x5B;
  Is(e[0x3010] == 0x5B, "and written through the back door");
  Is(RexGmProtect(e + 0x3000, 0x1000, REX_GM_WRITE, nullptr), "the watch ends");
  e[0x3010] = 0x5C, e[0x6010] = 0x77;
  Is(RexGmDecommit(o + 0x3000, 0x2000) && RexGmCommit(o + 0x3000, 0x2000, REX_GM_WRITE) && e[0x3010] == 0, "memory given back and taken again is empty");
  Is(e[0x6010] == 0x77, "the rest of the piece is untouched");
  Is(RexGmDecommit(o, 0x10000) && !RexGmShadowFor((u64)e + 0x3010), "a whole piece given back is gone");
  Is(RexGmCommit(o + 0x3000, 0x1000, REX_GM_WRITE) && e[0x3010] == 0 && e[0x6010] == 0, "and comes back empty");
  RexGmShutdown();
  Is(model::pages.empty() && model::kept.empty(), "nothing stays mapped or reserved at the end");
#endif
  return failed != 0;
}
