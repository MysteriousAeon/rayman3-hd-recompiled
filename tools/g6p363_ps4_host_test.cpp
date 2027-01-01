// G6-P363: the parts of the PS4 port that need no console: saves, album photos, settings file, recognition of our own
// photos. Built and run by tools/g6p363_ps4_integration_regression.py; the argument is an empty folder.
#include <cstdio>
#include <fstream>
#include <map>
#include <random>
#include <sstream>
#include <string>

#include "../ports/ps4/patches/ps4_headers/r3hd_ps4_photo.h"
#include "../ports/ps4/patches/ps4_headers/r3hd_ps4_savestore.h"
#include "../ports/ps4/src/r3hd_ps4_settings.h"
#include "native_renderer/src/ps4_album.h"
#if !defined(_WIN32)
#include "m20_save_commit.h"
#endif

namespace fs = std::filesystem;
namespace save = rex::r3hd_ps4_savestore;
namespace photo = rex::r3hd_ps4_photo;
using photo::Fill;
using Tree = std::map<std::string, std::string>;
using State = save::Store::State;

static int failed = 0, passed = 0;
static void Check(bool ok, const std::string& what) {
  ok ? ++passed : ++failed;
  if (!ok) std::printf("FAIL %s\n", what.c_str());
}

static void Put(const fs::path& p, const std::string& text) {
  fs::create_directories(p.parent_path());
  std::ofstream(p, std::ios::binary) << text;
}
static Tree Read(const fs::path& root) {
  Tree out;
  if (!fs::exists(root)) return out;
  for (const auto& e : fs::recursive_directory_iterator(root)) {
    if (!e.is_regular_file()) continue;
    std::ifstream f(e.path(), std::ios::binary);
    std::stringstream s;
    s << f.rdbuf();
    out[e.path().lexically_relative(root).generic_string()] = s.str();
  }
  return out;
}

struct Box : save::Container {
  fs::path at;
  save::Mount read = save::Mount::kOk, write = save::Mount::kOk;
  bool unmount = true;
  int deleted = 0, described = 0, writes = 0, open = 0;
  uint64_t room = 0;
  bool deletable = true;
  explicit Box(fs::path p) : at(std::move(p)) {}
  save::Mount MountRead(fs::path* p) override {
    if (read != save::Mount::kOk) return read;
    if (!fs::exists(at)) return save::Mount::kNotFound;
    ++open;
    *p = at;
    return read;
  }
  save::Mount MountWrite(fs::path* p, uint64_t bytes) override {
    room = bytes;
    if (write != save::Mount::kOk) return write;
    ++writes, ++open;
    fs::create_directories(at);
    *p = at;
    return write;
  }
  bool Unmount() override { return --open, unmount; }
  bool Delete() override {
    if (!deletable) return false;
    ++deleted;
    fs::remove_all(at);
    read = write = save::Mount::kOk;
    return true;
  }
  void Describe() override { ++described; }
};

static const fs::path kTitle = fs::path("B13EBABEBABEBABE") / "5841123F";
static const std::string kSave = (kTitle / "SAVE").generic_string(), kPhoto = (kTitle / "P_1").generic_string();
static std::string fault;
// A container that takes no new folder below this path. Made new, it is large enough.
static fs::path full;
static int full_code = ENOSPC;
static int NoFolder(const fs::path& folder) {
  const auto rel = folder.lexically_normal().lexically_relative(full.lexically_normal());
  return !full.empty() && !rel.empty() && *rel.begin() != ".." && !fs::exists(folder) ? full_code : 0;
}
struct FullBox : Box {
  using Box::Box;
  bool Delete() override {
    if (!Box::Delete()) return false;
    full.clear();
    return true;
  }
};

static void Saves(const fs::path& root) {
  int n = 0;
  auto next = [&](const char* user = "u1") { return root / ("case" + std::to_string(++n)) / user; };
  {  // a new player, then stored, then loaded in the next session
    const fs::path u = next();
    Box box(u / "../box");
    save::Store a(u, kTitle);
    Check(a.Load(box) == State::kReady && !a.dirty() && Read(a.live()).empty(), "new player");
    Check(a.Sync(box) && box.writes == 0, "nothing changed: the container is not opened");
    Put(a.live() / kSave, "one");
    a.MarkDirty();
    Check(save::There(u / "pending_sync"), "a change is noted before it is stored");
    Check(a.Sync(box) && Read(box.at / "profile") == Tree{{kSave, "one"}} && box.described == 1, "stored");
    Check(!save::There(u / "pending_sync") && box.open == 0, "note gone, container closed");
    save::Store b(u, kTitle);
    Check(b.Load(box) == State::kReady && !b.dirty() && Read(b.live()) == Tree{{kSave, "one"}}, "loaded again");
    Check(!save::There(u / "set_aside"), "an equal local copy leaves nothing aside");
    fs::remove_all(u);  // another console, or /data was emptied
    save::Store c(u, kTitle);
    Check(c.Load(box) == State::kReady && Read(c.live()) == Tree{{kSave, "one"}}, "loaded without a local copy");
    // a second user of the console gets nothing of the first
    const fs::path other = u / "../u2";
    Box box2(u / "../box2");
    save::Store d(other, kTitle);
    Check(d.Load(box2) == State::kReady && Read(d.live()).empty(), "another user starts empty");
    Put(d.live() / kSave, "second");
    d.MarkDirty();
    Check(d.Sync(box2) && Read(c.live()) == Tree{{kSave, "one"}} && Read(box.at / "profile") == Tree{{kSave, "one"}}, "users stay apart");
  }
  {  // the first layout of the port is taken over once and replaced only when everything is stored
    const fs::path u = next();
    Box box(u / "../box");
    Put(box.at / "5841123F/SAVE", "old");
    Put(box.at / "ds4_speaker.cfg", "speaker");
    save::Store a(u, kTitle);
    const Tree want{{kSave, "old"}, {"ds4_speaker.cfg", "speaker"}};
    Check(a.Load(box) == State::kReady && a.dirty() && Read(a.live()) == want, "first layout loaded");
    fault = "SAVE";
    Put(a.live() / kSave, "newer");
    Check(!a.Sync(box) && save::There(u / "pending_sync"), "a write fails");
    Check(a.note().find("open ") != std::string::npos && a.note().find("/SAVE, error ") != std::string::npos, "the message names the step and the file: " + a.note());
    fault.clear();
    // Not one byte was copied for it: the first layout has only moved. Without the local folder it is still found.
    Check(Read(box.at) == Tree{{"profile/" + kSave, "old"}, {"ds4_speaker.cfg", "speaker"}}, "a failed write keeps the save of the first layout");
    save::Store late(u.string() + "_new", kTitle);
    Check(late.Load(box) == State::kReady && late.dirty() && Read(late.live()) == want, "and the next start finds it");
    Put(a.live() / kSave, "old");
    Check(a.Sync(box) && Read(box.at / "profile") == want && !Read(box.at).count("5841123F/SAVE"), "then it is replaced");
  }
  {  // the local state is newer: power was cut before it was stored
    const fs::path u = next();
    Box box(u / "../box");
    Put(box.at / "profile" / kSave, "stored");
    save::Touch(box.at / "profile.ok");
    Put(u / "profiles" / kSave, "newer");
    save::Touch(u / "pending_sync");
    save::Store a(u, kTitle);
    Check(a.Load(box) == State::kReady && a.dirty() && Read(a.live()) == Tree{{kSave, "newer"}}, "the newer local state wins");
    Check(Read(u / "set_aside") == Tree{{kSave, "stored"}}, "the older one is put aside");
    Check(a.Sync(box) && Read(box.at / "profile") == Tree{{kSave, "newer"}}, "and stored");
  }
  {  // no note, but different: a backup was restored on the console
    const fs::path u = next();
    Box box(u / "../box");
    Put(box.at / "profile" / kSave, "backup");
    save::Touch(box.at / "profile.ok");
    Put(u / "profiles" / kSave, "local");
    save::Store a(u, kTitle);
    Check(a.Load(box) == State::kReady && Read(a.live()) == Tree{{kSave, "backup"}} && Read(u / "set_aside") == Tree{{kSave, "local"}},
          "a restored backup is used, the local state put aside");
  }
  {  // the player deleted the save in the console's settings
    const fs::path u = next();
    Box box(u / "../box");
    Put(u / "profiles" / kSave, "local");
    save::Store a(u, kTitle);
    Check(a.Load(box) == State::kReady && Read(a.live()).empty() && Read(u / "set_aside") == Tree{{kSave, "local"}}, "deleted in the console's settings");
  }
  for (const auto how : {save::Mount::kFailed, save::Mount::kBroken}) {  // cannot be read and nothing here: never overwritten
    const fs::path u = next();
    Box box(u / "../box");
    Put(box.at / "profile" / kSave, "there");
    box.read = how;
    save::Store a(u, kTitle);
    Check(a.Load(box) == State::kBlocked, "an unreadable container blocks");
    Put(a.live() / kSave, "new game");
    a.MarkDirty();
    Check(!a.Sync(box) && box.deleted == 0 && box.writes == 0 && Read(box.at / "profile") == Tree{{kSave, "there"}}, "and is left as it is");
  }
  {  // broken, with a copy here
    const fs::path u = next();
    Box box(u / "../box");
    Put(box.at / "junk", "x");
    box.read = box.write = save::Mount::kBroken;
    Put(u / "profiles" / kSave, "copy");
    save::Store a(u, kTitle);
    Check(a.Load(box) == State::kReady && box.deleted == 0 && a.dirty(), "broken: nothing is deleted at the start");
    Check(a.Sync(box) && box.deleted == 1 && Read(box.at / "profile") == Tree{{kSave, "copy"}}, "broken: made new from the copy");
  }
  {  // one file of the container cannot be read: nothing half loaded
    const fs::path u = next();
    Box box(u / "../box");
    Put(box.at / "profile" / kSave, "a");
    Put(box.at / "profile/other", "b");
    save::Touch(box.at / "profile.ok");
    fault = "other";
    save::Store a(u, kTitle);
    Check(a.Load(box) == State::kBlocked && Read(a.live()).empty() && box.open == 0, "an incomplete load is not used");
    fault.clear();
  }
  {  // a file fails in the middle; deletions wait; the unmount fails
    const fs::path u = next();
    Box box(u / "../box");
    Put(box.at / "profile" / kSave, "1");
    Put(box.at / "profile" / kPhoto, "photo");
    save::Touch(box.at / "profile.ok");
    save::Store a(u, kTitle);
    a.Load(box);
    Put(a.live() / kSave, "2");
    fs::remove(a.live() / kPhoto);
    a.MarkDeleted();
    fault = "SAVE";
    Check(!a.Sync(box) && a.dirty() && Read(box.at / "profile") == Tree{{kSave, "1"}, {kPhoto, "photo"}}, "a failed write changes and deletes nothing");
    fault.clear();
    box.unmount = false;
    Check(!a.Sync(box) && a.dirty() && save::There(u / "pending_sync"), "a failed unmount is not taken for stored");
    box.unmount = true;
    Check(a.Sync(box) && Read(box.at / "profile") == Tree{{kSave, "2"}}, "stored later, with the deletion");
    box.write = save::Mount::kFailed;
    a.MarkDirty();
    Check(!a.Sync(box) && a.dirty(), "no space: tried again later");
  }
  {  // stopped between the two renames of a load
    const fs::path u = next();
    Box box(u / "../box");
    box.read = save::Mount::kFailed;
    Put(u / "profiles.old" / kSave, "kept");
    Put(u / "profiles.new" / kSave, "half");
    save::Store a(u, kTitle);
    a.Load(box);
    Check(Read(a.live()) == Tree{{kSave, "kept"}}, "an interrupted load gives the former state back");
  }
  {  // an empty folder with a note must not empty the container
    const fs::path u = next();
    Box box(u / "../box");
    Put(box.at / "profile" / kSave, "there");
    save::Touch(box.at / "profile.ok");
    save::Touch(u / "pending_sync");
    save::Store a(u, kTitle);
    Check(a.Load(box) == State::kReady && Read(a.live()) == Tree{{kSave, "there"}}, "a note without a state is ignored");
  }
  const std::string slot = (kTitle / "00000001/RAY/RAY").generic_string(), photo1 = (kTitle / "00000001/ P_1/ P_1").generic_string();
  // The second user of a real console (2027-01-01): the first layout in a container that takes no folder any more, whether the
  // first layout could be moved before or not. The log only said "open .../RAY/RAY, error 2".
  for (const bool moved : {false, true}) {
    const fs::path u = next("177B5155"), other = u / "../177B5156";
    FullBox box(u / "../box1");
    Box box2(u / "../box2");
    Put(box.at / (moved ? "profile/" + photo1 : "5841123F/00000001/ P_1/ P_1"), "photo");
    Put(box.at / "ds4_speaker.cfg", "1");
    Put(box2.at / "profile" / slot, "of the other user");
    save::Touch(box2.at / "profile.ok");
    save::Store a(u, kTitle), b(other, kTitle);
    Check(a.Load(box) == State::kReady && a.dirty() && b.Load(box2) == State::kReady, "full container: loaded");
    Put(a.live() / slot, "new save");
    a.MarkDirty();
    full = box.at;
    box.deletable = false;
    const Tree before = Read(box.at);
    Check(!a.Sync(box) && Read(a.live()).count(slot) && save::There(u / "pending_sync"), "full container: not taken for stored");
    Check(a.note().find("make the folder ") != std::string::npos && a.note().find("error " + std::to_string(ENOSPC)) != std::string::npos, "full container: the reason is named: " + a.note());
    Check(Read(box.at).size() == before.size() && Read(u / "container_copy").size() == before.size() && box.open == 0, "full container: it stays when it cannot be deleted");
    box.deletable = true;
    const Tree want{{slot, "new save"}, {photo1, "photo"}, {"ds4_speaker.cfg", "1"}};
    save::Store again(u, kTitle);  // the next start
    Check(again.Load(box) == State::kReady && Read(again.live()) == want && again.dirty(), "full container: the next start keeps the newer state");
    Check(again.Sync(box) && box.deleted == 1 && Read(box.at / "profile") == want && save::There(box.at / "profile.ok") && !again.dirty(), "full container: made new and stored: " + again.note());
    Check(Read(u / "container_copy").size() == before.size() && box.room > 3 * 32768, "full container: what was in it is kept beside");
    save::Store later(u, kTitle);
    Check(later.Load(box) == State::kReady && !later.dirty() && Read(later.live()) == want, "full container: and loaded as usual from then on");
    Check(Read(b.live()) == Tree{{slot, "of the other user"}} && Read(box2.at / "profile") == Tree{{slot, "of the other user"}} && box2.deleted == 0, "full container: the other user has nothing of it");
  }
  {  // a container that has become full in the new layout, and one that fails for another reason
    const fs::path u = next();
    FullBox box(u / "../box");
    Put(box.at / "profile" / kSave, "1");
    save::Touch(box.at / "profile.ok");
    save::Store a(u, kTitle);
    a.Load(box);
    Put(a.live() / kSave, "2");
    a.MarkDirty();
    fault = "SAVE";
    errno = 0;
    Check(!a.Sync(box) && box.deleted == 0, "an ordinary error does not make the container new");
    fault.clear();
    Put(a.live() / photo1, "photo");
    full = box.at;
    const bool stored = a.Sync(box);
    Check(stored && box.deleted == 1 && Read(box.at / "profile") == Tree{{kSave, "2"}, {photo1, "photo"}}, "full in the new layout: made new: " + a.note());
    Put(a.live() / (kTitle / "00000001/ P_2/ P_2"), "photo");
    a.MarkDirty();
    full = box.at;
    Check(!a.Sync(box) && box.deleted == 1 && a.dirty(), "only once in a run");
    full.clear();
    Check(a.Sync(box) && !a.dirty(), "and stored when it is possible");
  }
  {  // stopped right after the deletion
    const fs::path u = next();
    Box box(u / "../box");
    Put(u / "profiles" / kSave, "all");
    save::Touch(u / "pending_sync");
    save::Store a(u, kTitle);
    Check(a.Load(box) == State::kReady && a.dirty() && Read(a.live()) == Tree{{kSave, "all"}} && a.Sync(box) && Read(box.at / "profile") == Tree{{kSave, "all"}}, "stopped after the deletion: nothing is lost");
  }
  {  // what is still being written is not a save; a deleted photo leaves no folder behind
    const fs::path u = next();
    const std::string staged = (kTitle / ".staging/102.1/content/RAY").generic_string();
    Box box(u / "../box");
    Put(box.at / "profile" / staged, "left by an earlier version");
    Put(box.at / "profile" / photo1, "photo");
    Put(box.at / "profile" / slot, "1");
    save::Touch(box.at / "profile.ok");
    save::Store a(u, kTitle);
    Check(a.Load(box) == State::kReady && Read(a.live()) == Tree{{photo1, "photo"}, {slot, "1"}}, "staging: not loaded");
    Put(a.live() / staged, "half");
    fs::remove_all((a.live() / photo1).parent_path());
    a.MarkDeleted();
    Check(a.Sync(box) && Read(box.at / "profile") == Tree{{slot, "1"}} && !save::There(box.at / "profile" / kTitle / ".staging"), "staging: not stored");
    Check(!save::There((box.at / "profile" / photo1).parent_path()) && save::There(a.live() / staged), "the folder of a deleted photo goes, too; the staged file is not touched");
  }
}

static void Photos(const fs::path& root) {
  std::string empty("AAAA\x00\x02\x00\x00", 8);
  empty.resize(photo::kPhotoFileBytes);
  for (const char* name : {" P_0", " P_RAY150", "P_0"}) Check(photo::IsPhotoName(name), std::string("a photo:") + name);
  for (const char* name : {"RAY1", "", "  ", " RAY", "XP_0"}) Check(!photo::IsPhotoName(name), std::string("no photo: ") + name);
  const fs::path file = root / " P_7";
  Put(file, empty);
  Check(photo::IsEmptyPhoto(file) && photo::FillCreated() == Fill::kNothing, "an old empty photo stays");
  photo::NoteCreated("SAVE", file);
  Check(photo::FillCreated() == Fill::kNothing, "a save is not a photo");
  photo::NoteCreated(" P_7", file);
  Check(photo::FillCreated() == Fill::kNoSnapshot && photo::IsEmptyPhoto(file), "no picture was taken");
  std::vector<uint8_t> screen(64 * 36 * 4);
  std::mt19937 r(5);
  for (auto& b : screen) b = uint8_t(r());
  photo::SetSnapshotFromBGRA(screen.data(), 64, 36, 64);
  photo::NoteCreated(" P_7", file);
  Put(file, empty.substr(0, 8));
  Check(photo::FillCreated() == Fill::kLater, "a photo of which only the header is written waits");
  fs::remove(file);
  Check(photo::FillCreated() == Fill::kLater, "one that is not in its place yet waits, too");
  Put(file, empty);
  Check(photo::FillCreated() == Fill::kDone && !photo::IsEmptyPhoto(file), "filled when it is complete");
  const std::string made = Read(root)[" P_7"];
  Check(made.size() == empty.size() && made.compare(0, 8, empty, 0, 8) == 0, "size and header stay");
  const auto* data = reinterpret_cast<const uint8_t*>(made.data()) + 8;
  const auto ours = [](const uint8_t* d, bool tiled = false, size_t n = r3plume::kAlbumBytes) { return r3plume::IsOwnAlbumPhoto(d, n, tiled); };
  Check(ours(data) && ours(data, true), "our photo is recognized");
  Check(!ours(data, true, r3plume::kAlbumBytes - 1) && !ours(nullptr, true), "not a shorter one, or none");
  std::vector<uint8_t> swapped(data, data + r3plume::kAlbumBytes), marked = swapped;
  for (size_t i = 0; i < swapped.size(); i += 2) std::swap(swapped[i], swapped[i + 1]);
  Check(!ours(swapped.data()), "a linear big-endian picture is not ours");
  for (uint8_t value : {0x00, 0xFF}) {  // drawn white on a console before
    const std::vector<uint8_t> plain(r3plume::kAlbumBytes, value);
    Check(ours(plain.data(), true), "a photo without a picture is read our way");
  }
  for (size_t i = 0; i < 100 * 8; i += 8) {  // 100 blocks in the order that an encoder of opaque pictures does not write
    marked[i] = marked[i + 1] = marked[i + 3] = 0, marked[i + 2] = 1;
    swapped[i] = swapped[i + 1] = swapped[i + 2] = 0, swapped[i + 3] = 1;
  }
  Check(ours(marked.data()), "a few odd blocks do not change it");
  Check(!ours(swapped.data()), "nor for a picture of the title");
  Check(photo::FillCreated() == Fill::kNothing, "filled once only");
  photo::NoteCreated(" P_7", file);
  Check(photo::FillCreated() == Fill::kHasPicture && Read(root)[" P_7"] == made, "a photo with a picture is not touched");
}

#if !defined(_WIN32)
// The title saves through a staging folder (tools/m20_save_commit.h): create, write, close. As in the engine, with the port's
// step before the commit (r3hd_ps4_savedata.h BeforeCommit, here without the console's log).
static save::Store* player = nullptr;
static Fill filled = Fill::kNothing;
static bool BeforeCommit(const m20save::Stage& stage) {
  player->MarkDirty();
  filled = photo::FillStaged(stage.content);
  return filled != Fill::kFailed;
}
static bool SaveStaged(const fs::path& title, const std::string& name, const std::string& data, bool poison = false) {
  m20save::Stage stage;
  if (!m20save::Begin(title / m20save::kStagingDirName, &stage)) return false;
  stage.live = title / "00000001" / name;
  Put(stage.content / name, data);
  if (poison) m20save::NoteWriteFailure(stage.content / name);
  return m20save::Commit(stage) == m20save::Result::kOk;
}
static void Staged(const fs::path& root) {
  std::string empty("AAAA\x00\x02\x00\x00", 8);
  empty.resize(photo::kPhotoFileBytes);
  m20save::state().before_commit = &BeforeCommit;
  for (const bool migrated : {false, true}) {
    const std::string name = migrated ? "staged, migrated: " : "staged, fresh: ";
    const fs::path u = root / (migrated ? "migrated" : "fresh");
    Box box(u / "box");
    if (migrated) Put(box.at / "5841123F/00000001/OLD/OLD", "old");
    save::Store store(u / "user", kTitle);
    store.Load(box);
    store.Sync(box);
    player = &store;
    Check(!store.dirty() && SaveStaged(store.title(), "RAY", "save") && store.dirty() && filled == Fill::kNothing, name + "a save is noted for the container");
    Check(store.Sync(box) && Read(box.at / "profile").size() == (migrated ? 2 : 1), name + "and stored");
    const fs::path file = store.title() / "00000001/ P_RAY09/ P_RAY09";
    Check(SaveStaged(store.title(), " P_RAY09", empty) && filled == Fill::kDone && !photo::IsEmptyPhoto(file) && fs::file_size(file) == empty.size(), name + "a photo has its picture");
    Check(photo::FillCreated() == Fill::kNothing && store.dirty() && store.Sync(box), name + "once, and noted");
    const std::string stored = (kTitle / "00000001/ P_RAY09/ P_RAY09").generic_string();
    const std::string made = Read(box.at / "profile")[stored];
    Check(made == Read(store.live())[stored] && made.compare(0, 8, empty, 0, 8) == 0 && made != empty, name + "the container has the same picture");
    // a commit that fails leaves the former photo, here and in the container
    Check(!SaveStaged(store.title(), " P_RAY09", empty, true) && Read(store.live())[stored] == made, name + "a failed write keeps the former photo");
    m20save::SetFault(m20save::Fault::kReplace);
    Check(!SaveStaged(store.title(), " P_RAY09", empty) && Read(store.live())[stored] == made, name + "a failed exchange, too");
    m20save::state().before_commit = [](const m20save::Stage&) { return false; };
    Check(!SaveStaged(store.title(), " P_RAY09", empty) && Read(store.live())[stored] == made, name + "and a picture that cannot be written");
    m20save::state().before_commit = &BeforeCommit;
    Check(!save::There(store.title() / ".staging") && store.Sync(box) && Read(box.at / "profile")[stored] == made, name + "nothing is left over");
  }
  m20save::state().before_commit = nullptr;
  Check(SaveStaged(root / "other system", " P_1", empty) && photo::IsEmptyPhoto(root / "other system/00000001/ P_1/ P_1"), "staged: without the port's step nothing changes");
}
#endif

static void Settings() {
  Tree got;
  r3hd_ps4_settings::ForEach("# R3HD_A=1\n#R3HD_A=1\r\n R3HD_B = two \r\nPATH=/x\nR3HD_C=\nR3HD_D\nR3HD_E=a=b", [&](const char* k, const char* v) { got[k] = v; });
  Check(got == Tree{{"R3HD_B", "two"}, {"R3HD_E", "a=b"}}, "settings file");
  got.clear();
  r3hd_ps4_settings::ForEach(("R3HD_LONG=" + std::string(400, 'x') + "\nR3HD_OK=1").c_str(), [&](const char* k, const char* v) { got[k] = v; });
  Check(got == Tree{{"R3HD_OK", "1"}}, "a line that is too long is left out whole");
}

int main(int argc, char** argv) {
  if (argc != 2) return 2;
  save::WriteFault = [](const fs::path& to) { return !fault.empty() && to.filename() == fault; };
  save::FolderFault = &NoFolder;
  Saves(fs::path(argv[1]) / "saves");
  Photos(fs::path(argv[1]) / "photos");
#if !defined(_WIN32)
  Staged(fs::path(argv[1]) / "staged");
#else
  std::printf("host test: staged saves need a POSIX system\n");
#endif
  Settings();
  std::printf("host test: %d passed, %d failed\n", passed, failed);
  return failed != 0;
}
