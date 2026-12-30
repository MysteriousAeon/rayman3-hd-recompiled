#!/usr/bin/env python3
"""G6-P318 (D-548): the Switch's vibration, buttons, button pictures and package. Linux with clang++; no console.

    g6p318_switch_controls_regression.py [GAME_FOLDER [PICTURES_OUT]]

Without a game folder the pictures are tested on blocks made here. With one, the whole of the title's fix.btf is read through the overlay as
the console does; PICTURES_OUT then gets the changed pages as PNG (they show the title's artwork: private)."""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HERE = ROOT / "tools/portability/switch"
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(HERE))
from r3hd_profile_env import profile_env  # noqa: E402
bad = 0


def check(name: str, ok) -> None:
    global bad
    bad += not ok
    print("ok  " if ok else "FAIL", name)


VIBRATION = r"""
#include <cstdio>
#include "vibration.h"
using namespace r3hd_vibration;
int main() {
  int bad = 0;
  auto ok = [&](const char* n, bool v) { printf("%s %s\n", v ? "ok  " : "FAIL", n); bad += !v; };
  ok("off when nothing is set, for 0, off and nonsense", !Wanted(nullptr) && !Wanted("") && !Wanted("0") && !Wanted("off") && !Wanted("101") && !Wanted("5x") && !Wanted("-5") && !Wanted("050"));
  ok("on for 1 to 100", Wanted("1") && Wanted("35") && Wanted("100"));
  const Sides full = From(65535, 65535);
  ok("full strength: never more than 0.30 low and 0.20 high, one band a side",
     full.left == Amplitude{0.30f, 0} && full.right == Amplitude{0, 0.20f} && full.both == Amplitude{0.30f, 0.20f});
  ok("nothing asked, nothing sent", From(0, 0).left == Amplitude{} && From(0, 0).right == Amplitude{});
  Watch w;
  ok("starts at once", w.Ask(true, 1000) && !w.Due(1100));
  ok("the title is silent: stops by itself", !w.Due(1399) && w.Due(1400) && !w.Due(1500));
  bool went_on = true, ended = false;
  uint64_t end = 0;
  for (uint64_t t = 2000; t < 9000 && !ended; t += 16) { ended = !w.Ask(true, t); if (ended) end = t; }
  ok("asked for again and again: ends after three seconds", went_on && end >= 5000 && end < 5020);
  ok("then a rest of a second", !w.Ask(true, end + 500) && !w.Ask(true, end + 999) && w.Ask(true, end + 1000));
  ok("off is off at once", !w.Ask(false, end + 1100) && !w.Due(end + 9000));
  return bad;
}
"""
PICTURES = r"""
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <iterator>
#include "button_pictures.h"
using namespace r3hd_buttons;
static std::string All(const char* p) { std::ifstream f(p, std::ios::binary); return {std::istreambuf_iterator<char>(f), {}}; }
int main(int argc, char** argv) {
  if (argc == 5) {  // records, file, out, bytes a read
    const auto r = Parse(All(argv[1]));
    std::string data = All(argv[2]);
    const size_t step = std::strtoull(argv[4], nullptr, 10);
    Counts n;
    for (size_t at = 0; at < data.size(); at += step) {
      const Counts c = After(r, at, reinterpret_cast<uint8_t*>(data.data()) + at, std::min(step, data.size() - at));
      n.laid += c.laid, n.other += c.other, n.split += c.split;
    }
    std::ofstream(argv[3], std::ios::binary) << data;
    printf("%zu %zu %zu %zu\n", r.size(), n.laid, n.other, n.split);
    return 0;
  }
  int bad = 0;
  auto ok = [&](const char* n, bool v) { printf("%s %s\n", v ? "ok  " : "FAIL", n); bad += !v; };
  srand(7);
  int worst = 0, moved = 0;
  for (int turn = 0; turn < 4000; ++turn) {
    const size_t size = turn & 1 ? 16 : 8;
    uint8_t block[16], was[16];
    for (auto& b : block) b = uint8_t(rand());
    if (size == 8 && Word(block, 2) <= Word(block + 2, 2)) continue;  // the title's opaque blocks
    const auto before = Unpack(block, size);
    Pack(before, was, size);
    const auto after = Unpack(was, size);
    for (int i = 0; i < 16; ++i) for (int c = 0; c < 4; ++c)
      if (c == 3 || size == 8 || (before[i][3] > 8)) worst = std::max(worst, std::abs(before[i][c] - after[i][c]));
  }
  ok("a block unpacked and packed again is nearly the same (a step of its own scale at most)", worst <= 43);
  std::string file("R3HDBTN1", 8);
  const uint32_t count = 2;
  file.append(reinterpret_cast<const char*>(&count), 4);
  uint8_t data[64] = {};
  for (int i = 0; i < 64; ++i) data[i] = uint8_t(i * 37 + 11);
  data[1] = 0xF0, data[3] = 0x10;  // more or less a block with four colours
  Record a = {}, b = {};
  a.offset = 1016, a.size = 8, a.check = Check(data + 16, 8);
  b.offset = 1032, b.size = 16, b.check = Check(data + 32, 16);
  for (auto* r : {&a, &b}) for (auto& t : r->texel) t[0] = 200, t[1] = 40, t[2] = 40, t[3] = 255, t[4] = 255;
  for (const auto& r : {a, b}) file.append(reinterpret_cast<const char*>(&r), sizeof r);
  const auto records = Parse(file);
  ok("the file is read", records.size() == 2);
  ok("a cut or a foreign file is refused", Parse(file.substr(0, 100)).empty() && Parse("R3HDBTN2" + file.substr(8)).empty() && Parse("").empty());
  uint8_t copy[64];
  std::memcpy(copy, data, 64);
  Counts n = After(records, 1000, data, 64);
  bool ours = true, rest = true;
  uint8_t x[16];
  std::memcpy(x, data + 32, 16); Exchange(x, 16);
  for (const auto& t : Unpack(x, 16)) ours &= std::abs(t[0] - 200) < 8 && std::abs(t[1] - 40) < 8 && t[3] == 255;
  std::memcpy(x, data + 16, 8); Exchange(x, 8);
  for (const auto& t : Unpack(x, 8)) ours &= std::abs(t[0] - 200) < 8 && std::abs(t[2] - 40) < 8 && t[3] == 255;
  for (int i = 0; i < 64; ++i) if (i < 16 || (i >= 24 && i < 32) || i >= 48) rest &= data[i] == copy[i];
  ok("our texels are in both kinds of block, the bytes around are the title's", n.laid == 2 && !n.other && !n.split && ours && rest);
  n = After(records, 1000, data, 64);
  ok("a block that is not the title's own stays", n.laid == 0 && n.other == 2);
  std::memcpy(data, copy, 64);
  n = After(records, 1000, data, 20);
  ok("a block cut by the end of a read stays", n.split == 1 && !n.laid && !std::memcmp(data, copy, 64));
  return bad;
}
"""


def build(tmp: Path, name: str, text: str) -> Path:
    (tmp / f"{name}.cpp").write_text(text)
    subprocess.run([os.environ.get("CXX", "clang++"), "-std=c++20", "-O1", "-Wall", "-Werror", "-Wno-unused-variable", f"-I{HERE / 'app'}",
                    str(tmp / f"{name}.cpp"), "-o", str(tmp / name)], check=True)
    return tmp / name


def game_pages(tmp: Path, program: Path, game: Path, out) -> None:
    import button_pictures
    import r3hd_button_prompts as p
    import r3hd_mods as m
    data = button_pictures.make(game)
    (tmp / "b.bin").write_bytes(data)
    btf = game / "GAMEDATAbin/fix.btf"
    for step in (1 << 16, 1 << 26):
        said = subprocess.run([program, tmp / "b.bin", btf, tmp / "fix.btf", str(step)], check=True, capture_output=True, text=True).stdout.split()
        check(f"fix.btf in reads of {step} bytes: {said[1]} of {said[0]} blocks, none foreign, none cut", said[0] == said[1] and said[2:] == ["0", "0"] and int(said[0]) > 1000)
    new, old = (tmp / "fix.btf").read_bytes(), btf.read_bytes()
    listed = {int.from_bytes(data[i:i + 8], "little") // 8 * 8 for i in range(12, len(data), 96)}
    blocks = {i for i in range(0, len(old), 8) if old[i:i + 8] != new[i:i + 8]}
    check("nothing outside the listed blocks changed", len(old) == len(new) and all(b in listed or b - 8 in listed for b in blocks))
    if out:
        out.mkdir(parents=True, exist_ok=True)
        for name in (m.FONT["atlas"], "menu\\mnu_xb512_en.dds", *(q[0] for q in p.PAGES)):
            _, entry, w, h, fmt = m.resolve_texture(game, {"entry": name, "bundles": ["GAMEDATAbin/fix"]})[0]
            blobs = new[entry[2]:entry[2] + entry[1]], new[entry[4]:entry[4] + entry[3]]
            for k, level in enumerate(m.layout(w, h, fmt)[2][:2]):
                (out / f"{name.split(chr(92))[-1][:-4]}_{k}.png").write_bytes(m.write_png(*level[5:7], m.decode_level(*level[5:7], m.level_rows(blobs, level, fmt), fmt)))


def source() -> None:
    import switch_fixes
    text = "".join(new for f, _, new in switch_fixes.EDITS if f == "src/input/switch/switch_input_driver.cpp")
    check("by position unless R3HD_BUTTONS=letter", 'std::strcmp(value, "letter") != 0' in text)
    check("vibration: not permitted unless wanted; stopped on disconnect, at the watch's word, when the program is left and at its end",
          all(t in text for t in ("hidPermitVibration(Rumbles())", "Silence(slot);  // the pad is gone", "slot->watch.Due(", "R3hdSilencePads", "watcher_.join();")))
    pack = (HERE / "pack.py").read_text(encoding="utf-8")
    check("the package: spoken lines in play have subtitles, seamless loops are active in HD+ and Vanilla, vibration defaults to 10%, the smoothing passes are left out",
          profile_env("hdplus")["R3HD_GAMEPLAY_SUBTITLES"] == "all"
          and profile_env("hdplus").get("R3HD_SEAMLESS_LOOPS") == "seamless"
          and profile_env("vanilla").get("R3HD_SEAMLESS_LOOPS") == "seamless"
          and all(t in pack for t in ('"R3HD_VIBRATION": "10"', '"R3HD_EDGE_SMOOTHING": "none"')))


def main() -> int:
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        for name, text in (("vibration", VIBRATION), ("pictures", PICTURES)):
            program = build(tmp, name, text)
            check(name, subprocess.run([program]).returncode == 0)
        if len(sys.argv) > 1:
            game_pages(tmp, tmp / "pictures", Path(sys.argv[1]), Path(sys.argv[2]) if len(sys.argv) > 2 else None)
    source()
    print("PASS" if not bad else f"FAIL {bad}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
