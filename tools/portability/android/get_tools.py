#!/usr/bin/env python3
"""Google's Android build parts from Google's own server, each checked against the checksum in Google's package list.
They stay under Google's own licence terms (developer.android.com/studio/terms) and are never put into this repository.

  get_tools.py list                                       the parts this port uses, with their sizes
  get_tools.py get FOLDER PART ...                        FOLDER/<part>; a part that is there is kept
      ndk          29.x for Linux, without the files of the other architectures (in the r3hd-cross image)
      build-tools  aapt2, d8, zipalign and apksigner for this computer (the last two steps need any Java 17 or newer)
      platform     android.jar of the version the app is compiled against
      platform-tools, emulator, image   adb, Google's emulator and an Android 14 for it that translates ARM64 programs on a PC
                   (about 8 GB unpacked). It shows whether the app starts and stops properly, never how fast a phone runs it."""
import hashlib
import re
import shutil
import stat
import sys
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

BASE = "https://dl.google.com/android/repository/"
IMAGES = "sys-img/google_apis/"
HOST = "windows" if sys.platform == "win32" else "linux"
PARTS = {"ndk": (r"ndk;29\.0\.\d+", "linux"), "build-tools": (r"build-tools;35\.0\.0", HOST), "platform": (r"platforms;android-35", None),
         "platform-tools": (r"platform-tools", HOST), "emulator": (r"emulator", HOST),
         "image": (r"system-images;android-34;google_apis;x86_64", None)}
NDK_SKIP = re.compile(r"/(lib/python3|python3|lib/(i686|arm-|riscv64|x86_64)-linux-android|usr/lib/(i686|arm|riscv64|x86_64)-linux-android"
                      r"|share/locale|simpleperf|shader-tools|sources/third_party)")


def find(tree, part):
    """(url, size, sha1) of the newest stable package of a part."""
    want, host = PARTS[part]
    got = []
    for p in tree.iter("remotePackage"):
        if not re.fullmatch(want, p.get("path")) or p.find("channelRef").get("ref") != "channel-0":
            continue
        for a in p.iter("archive"):
            c = a.find("complete")
            if a.findtext("host-os") == host:
                got.append(([int(x.text) for x in p.find("revision") if x.text.isdigit()], c.findtext("url"),
                            int(c.findtext("size")), c.findtext("checksum")))
    if not got:
        sys.exit(f"{part}: not in Google's package list")
    return max(got)[1:]


def unpack(zp: Path, out: Path, skip=None):
    """The archive without its top folder. Names that leave the folder are refused."""
    with zipfile.ZipFile(zp) as z:
        for i in z.infolist():
            rel = i.filename.partition("/")[2]
            if not rel or i.is_dir() or skip and skip.search("/" + rel):
                continue
            if ".." in rel.split("/") or ":" in rel or "\\" in rel:
                sys.exit(f"unexpected name in the archive: {i.filename}")
            p, mode = out / rel, i.external_attr >> 16
            p.parent.mkdir(parents=True, exist_ok=True)
            if stat.S_ISLNK(mode):
                p.symlink_to(z.read(i).decode())
                continue
            with z.open(i) as a, open(p, "wb") as b:
                shutil.copyfileobj(a, b, 1 << 22)
            p.chmod((mode & 0o777) or 0o644)


def main(argv):
    if argv[:1] not in (["list"], ["get"]) or argv[0] == "get" and (len(argv) < 3 or set(argv[2:]) - set(PARTS)):
        sys.exit(__doc__)
    lists = {}
    for name, at in (("", "repository2-3.xml"), (IMAGES, IMAGES + "sys-img2-3.xml")):
        with urllib.request.urlopen(BASE + at, timeout=60) as r:
            lists[name] = ET.fromstring(r.read())
    if argv[0] == "list":
        for part in PARTS:
            url, size, sha = find(lists[IMAGES if part == "image" else ""], part)
            print(f"{part:14} {size >> 20:5} MB  {url}  sha1 {sha}")
        return
    folder = Path(argv[1])
    for part in argv[2:]:
        out, part_of = folder / part, folder / (part + ".unpacking")
        if out.is_dir():
            print(part, "is there")
            continue
        url, size, sha = find(lists[IMAGES if part == "image" else ""], part)
        url = (IMAGES if part == "image" else "") + url
        if shutil.disk_usage(folder.parent if not folder.exists() else folder).free < (30 << 30) + 5 * size:
            sys.exit(f"{part}: unpacking it could leave less than 30 GB free on this drive")
        folder.mkdir(parents=True, exist_ok=True)
        zp, h, n = folder / (part + ".zip"), hashlib.sha1(), 0
        with urllib.request.urlopen(BASE + url, timeout=60) as r, open(zp, "wb") as f:
            while b := r.read(1 << 20):
                f.write(b)
                h.update(b)
                n += len(b)
        if n != size or h.hexdigest() != sha:
            zp.unlink()
            sys.exit(f"{part}: size or checksum differs from Google's list; removed")
        shutil.rmtree(part_of, ignore_errors=True)
        unpack(zp, part_of, NDK_SKIP if part == "ndk" else None)
        part_of.rename(out)
        zp.unlink()
        print(part, url, "sha1", sha, "ok")


if __name__ == "__main__":
    main(sys.argv[1:])
