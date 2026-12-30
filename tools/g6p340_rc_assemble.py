#!/usr/bin/env python3
"""G6-P340: puts the release candidate of all platforms together from programs that are built already, and checks it. It publishes nothing.

    g6p340_rc_assemble.py OUT STEP...        STEP: windows linux ports checks install sums        (each step is one run of its own; sums is the last)
    g6p340_rc_assemble.py OUT signed sums        takes over v200_rc2 as it is, with only the Android app signed anew (D-571)
    g6p340_rc_assemble.py OUT corrected checks sums        takes over v200_rc5 with a new Android app and new setup archives; no game program is new (D-575)
    g6p340_rc_assemble.py OUT final checks sums        the release itself: v200_rc6 with the reviewed texts in the Android app and the Switch setup, nothing else (D-576)

OUT gets dist/ (what a release would hold) and work/ (stage and logs). It takes the Windows programs of the build folder, the Linux archive of the
frozen v200_rc1, the Android libraries and the Switch program of the native build (tools/portability/dev_workflow.py), the files that have not
changed since 1.8.0, and Inno Setup in external/. Setups run only with /R3HDTEST=1 in made-up folders: nothing of this computer's own changes."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools/linux"), str(ROOT / "tools/portability")]
VERSION = "2.0.0"
DATA = Path(r"D:\Projects\rayman3hd-recomp-data")
RC1, RC2, RC5, RC6, PROTO = DATA / "v200_rc1", DATA / "v200_rc2", DATA / "v200_rc5", DATA / "v200_rc6", DATA / "native_proto"
OLD = ROOT / "private/work/v180rc/frozen_048356f/dist"
TURKISH, CONVERTER = OLD / "rayman3hd-turkish-1.0.1.zip", OLD / "Rayman3HDRecompiled-1.2.0-pc-save-converter.zip"
SOURCE = ROOT / "private/extracted/5841123F"
BUILD, LAUNCHER = ROOT / "private/work/rex/out/build/win-amd64-release", ROOT / "private/work/launcher/r3hd_launcher.exe"
QUIET = (0x00004000 | 0x08000000) if os.name == "nt" else 0   # low priority, no window
NAME = f"Rayman3HDRecompiled-{VERSION}-"
SETUP, PORTABLE, LINUX = NAME + "windows-x64-setup.exe", NAME + "windows-x64-portable.zip", NAME + "linux-x86_64.tar.gz"
APK, GRAPHICS, SWITCH, RELINK = NAME + "android-arm64.apk", NAME + "android-graphics-setup.zip", NAME + "switch-setup.zip", NAME + "switch-relink-kit.zip"
LGPL, LGPL_LINUX = f"r3hd-lgpl-source-{VERSION}.zip", f"r3hd-lgpl-source-{VERSION}-linux-x86_64.zip"
ASSETS = [SETUP, PORTABLE, LINUX, APK, GRAPHICS, SWITCH, RELINK, LGPL, LGPL_LINUX, CONVERTER.name, TURKISH.name]
PY = [sys.executable, "-B"]


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def need(ok, what):
    if not ok:
        raise SystemExit(f"G6P340_RC FAIL {what}")


class Candidate:
    def __init__(self, out):
        need(out.name == "v200_final" or out.name.startswith("v200_rc") and out.name not in [f"v200_rc{n}" for n in range(1, 7)], "OUT must be v200_final or a new v200_rcN folder; v200_rc1 to v200_rc6 are frozen")
        self.out, self.dist, self.work = out, out / "dist", out / "work"
        self.stage, self.logs = self.work / "stage", self.work / "logs"
        for p in (self.dist, self.logs):
            p.mkdir(parents=True, exist_ok=True)

    def run(self, log, *a, ok=True, **more):
        r = subprocess.run([str(x) for x in a], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", creationflags=QUIET, timeout=1800, **more)
        (self.logs / f"{log}.log").write_text(r.stdout + r.stderr, encoding="utf-8")
        need(not ok or r.returncode == 0, f"{log} rc={r.returncode}\n{(r.stdout + r.stderr)[-2000:]}")
        return r.stdout + r.stderr if ok else r.returncode

    def windows(self):
        payload = self.stage / "payload"
        need(not self.stage.exists(), "the stage exists; take a new folder")
        self.run("stage", *PY, "tools/r3hd_stage.py", "build", self.stage)
        m = json.loads((payload / "payload.json").read_bytes())
        need(m["version"] == VERSION and m["requires"]["codegen_checked"] is True, "stage version")
        for n in ("r3hd.exe", "rexruntime.dll", "rexgpu-xenos.dll", "ffmpeg.dll", "mspack.dll"):
            need(sha(payload / "bin" / n) == sha(BUILD / n) == sha(RC1 / "win_stage/payload/bin" / n), f"{n} is not the tested one of rc1")
        need(sha(payload / "app/r3hd_launcher.exe") == sha(LAUNCHER), "launcher")
        m.update(publishable=True, note=f"Rayman 3 HD Recompiled {VERSION} Windows distribution. Setup verifies and extracts the owner's supported Xbox 360 package.")
        (payload / "payload.json").write_bytes((json.dumps(m, indent=1) + "\n").encode())
        self.run("audit_payload", *PY, "tools/r3hd_release_audit.py", "payload", payload, "--public-release")
        import m46_lgpl
        m46_lgpl.check_package(self.stage / LGPL)
        need(not m46_lgpl.failures, m46_lgpl.failures)
        for p in (self.stage / LGPL, TURKISH, CONVERTER):
            shutil.copyfile(p, self.dist / p.name)
        self.run("iscc", ROOT / "external/innosetup/ISCC.exe", "/Q", f"/DPayloadDir={payload}", f"/DOutputDir={self.dist}", f"/DBundledMod={TURKISH}",
                 f"/DFlagDir={ROOT / 'private/release_1.1.0/rc1/work/flags'}", ROOT / "tools/installer/r3hd_setup.iss")
        (self.dist / f"Rayman3HDRecompiled-{VERSION}-setup.exe").rename(self.dist / SETUP)
        z = self.dist / PORTABLE
        self.run("portable", *PY, "tools/r3hd_portable_zip.py", "build", self.stage, z, "--development-id", "v200rc", "--public-release", "--recomplauncher",
                 "--crt-dir", ROOT / "private/work/v103_final/crt")
        for p in self.dist.glob(PORTABLE + ".*"):   # its own records; SHA256SUMS.txt covers the release
            p.replace(self.work / p.name)

    def linux(self):
        import r3hd_linux_package as P
        import r3hd_linux_release as R
        src = RC1 / "linux/r3hd-linux-g6p339.tar.gz"
        with tarfile.open(src) as f:
            files = {i.name.split("/", 1)[1]: f.extractfile(i).read() for i in f if i.isfile()}
        meta = json.loads(files["portable.json"])
        meta["development_id"] = "linux-2-0-0-experimental"   # as in every public Linux archive since 1.7.0; nothing else changes
        out = {**files, "portable.json": P.encoded(meta)}
        (self.dist / LINUX).write_bytes(R.pack(out))
        shutil.copyfile(RC1 / "linux" / LGPL_LINUX, self.dist / LGPL_LINUX)
        r = P.check(self.dist / LINUX)
        need(r["result"] == "PASS" and [n for n in out if out[n] != files[n]] == ["portable.json"], r)
        need(meta["lgpl"]["corresponding_source"]["sha256"] == sha(self.dist / LGPL_LINUX), "source archive")

    def apk(self, log, out, *more):
        self.run(log, *PY, "tools/portability/android/build_app.py", DATA / "android/apptools", ROOT / "external/rexglue-sdk/thirdparty/SDL3/android-project/app/src/main/java",
                 PROTO / "libs_android_device", out, "--dxc", PROTO / "dxc_android/arm64-v8a", *more)

    def apks(self):
        """The app for the release and, in a folder of their own, two private packages with the same signature that are never published."""
        only = self.out / "ACCEPTANCE-ONLY"
        only.mkdir(exist_ok=True)
        self.apk("apk", self.dist / APK, "--sign", "release")
        self.apk("apk_migrate", only / "ACCEPTANCE-ONLY-1-android-key-migration.apk", "--sign", "migrate")
        self.apk("apk_log", only / "ACCEPTANCE-ONLY-2-android-diagnostic.apk", "--sign", "release", "--debug-log")

    def signed(self):
        rows = [r.split("  ", 1) for r in (RC2 / "dist/SHA256SUMS.txt").read_text().splitlines()]
        need({n for _, n in rows} == set(ASSETS), "files of v200_rc2")
        for s, n in rows:
            need(sha(RC2 / "dist" / n) == s, f"v200_rc2 has changed: {n}")
            if n != APK:
                shutil.copyfile(RC2 / "dist" / n, self.dist / n)
                need(sha(self.dist / n) == s, n)
        self.apks()

        def parts(p):
            with zipfile.ZipFile(p) as f:
                return {i.filename: i.CRC for i in f.infolist() if not i.filename.startswith("META-INF/")}
        need(parts(self.dist / APK) == parts(RC2 / "dist" / APK), "the app differs from that of v200_rc2 in more than its signature")
        print("ten files as in v200_rc2; the app differs in its signature only")

    def corrected(self):
        """What the test of v200_rc5 needed: the app's Java part and the two setup archives are new. The other eight files and every game program are those of rc5."""
        rows = [r.split("  ", 1) for r in (RC5 / "dist/SHA256SUMS.txt").read_text().splitlines()]
        need({n for _, n in rows} == set(ASSETS), "files of v200_rc5")
        for s, n in rows:
            need(sha(RC5 / "dist" / n) == s, f"v200_rc5 has changed: {n}")
            if n not in (APK, GRAPHICS, SWITCH):
                shutil.copyfile(RC5 / "dist" / n, self.dist / n)
                need(sha(self.dist / n) == s, n)
        only = self.out / "ACCEPTANCE-ONLY"
        only.mkdir(exist_ok=True)
        self.apk("apk", self.dist / APK, "--sign", "release")
        self.apk("apk_log", only / "ACCEPTANCE-ONLY-android-diagnostic.apk", "--sign", "release", "--debug-log")
        self.archives(RC2 / "work/stage/payload", PROTO / "relink_kit_rc5" / RELINK)
        with zipfile.ZipFile(self.dist / APK) as a, zipfile.ZipFile(RC5 / "dist" / APK) as b:
            crc = [{i.filename: i.CRC for i in f.infolist() if not i.filename.startswith("META-INF/")} for f in (a, b)]
        other = sorted(n for n in crc[0].keys() | crc[1].keys() if crc[0].get(n) != crc[1].get(n))
        print("differs from the app of v200_rc5 in:", other)
        need("lib/arm64-v8a/libr3hd.so" not in other, "the game program of the app differs from v200_rc5")
        with zipfile.ZipFile(self.dist / SWITCH) as a, zipfile.ZipFile(RC5 / "dist" / SWITCH) as b:
            nro = "Rayman3HD-Switch-setup/app/program/r3hd.nro"
            need(a.read(nro) == b.read(nro), "the console's program differs from v200_rc5")

    def final(self):
        """The accepted v200_rc6 with the maintainer's reviewed Turkish in the app and the reviewed guide in the Switch setup. Nine files are taken over as they are."""
        need(not any(self.dist.iterdir()), "the folder is in use")
        rows = [r.split("  ", 1) for r in (RC6 / "dist/SHA256SUMS.txt").read_text().splitlines()]
        need({n for _, n in rows} == set(ASSETS), "files of v200_rc6")
        for s, n in rows:
            need(sha(RC6 / "dist" / n) == s, f"v200_rc6 has changed: {n}")
        self.apk("apk", self.dist / APK, "--sign", "release")
        self.archives(RC2 / "work/stage/payload", PROTO / "relink_kit_rc5" / RELINK)
        for s, n in rows:
            if n not in (APK, SWITCH):
                shutil.copyfile(RC6 / "dist" / n, self.dist / n)
                need(sha(self.dist / n) == s, n)

        def parts(p):
            with zipfile.ZipFile(p) as f:
                return {i.filename: i.CRC for i in f.infolist() if not i.filename.startswith("META-INF/")}
        for n, only in ((APK, "assets/tr.json"), (SWITCH, "Rayman3HD-Switch-setup/README.txt")):
            a, b = parts(self.dist / n), parts(RC6 / "dist" / n)
            other = [k for k in sorted(a.keys() | b.keys()) if a.get(k) != b.get(k)]
            need(other == [only], f"{n} differs from v200_rc6 in {other}")
            print(f"{n}: differs from v200_rc6 in {only} only")

    def ports(self):
        self.apks()
        self.archives(self.stage / "payload", PROTO / "relink_kit" / RELINK)

    def archives(self, payload, kit):
        dxc = PROTO / "deps/dxc-bin"
        card = self.work / "switch_card"
        if card.exists():   # made by an earlier run of this step
            shutil.rmtree(card)
        self.run("card", *PY, "tools/portability/switch/pack.py", PROTO / "switch_nro/r3hd_native_proto.nro", card)
        self.run("switch_setup", *PY, "tools/portability/pack_setup.py", card, payload, self.dist / SWITCH, VERSION, dxc)
        self.run("android_graphics", *PY, "tools/portability/pack_setup.py", "--android", payload, self.dist / GRAPHICS, VERSION, dxc)
        shutil.copyfile(kit, self.dist / RELINK)

    def checks(self):
        import r3hd_portable_zip as Z
        z = self.dist / PORTABLE
        self.run("portable_check", *PY, "tools/r3hd_portable_zip.py", "check", z)
        need(Z.compare_stage(self.stage if self.stage.exists() else RC2 / "work/stage", z)["result"] == "PASS", "installer stage and portable differ")
        top = "Rayman3HDRecompiled-Portable/"
        with zipfile.ZipFile(z) as f:
            meta = json.loads(f.read(top + "portable.json"))
            need(meta["publishable"] is True and meta["application_version"] == meta["release_version"] == VERSION and "development_id" not in meta, "portable.json")
            need(json.loads(f.read(top + "recomplauncher.json")) == json.loads((ROOT / "config/release/recomplauncher.json").read_bytes()), "recomplauncher.json")
            for n in ("app/README.txt", "PORTABLE.txt"):
                t = f.read(top + n).decode()
                need(VERSION in t and "1.8.0" not in t and "1.9.0" not in t, n)
        env = dict(os.environ, PYTHONPATH=os.pathsep.join([str(ROOT / "private/work/g6p162/validator"), str(ROOT / "tools")]))
        r = self.run("recomplauncher", *PY, "tools/g6p162_recomplauncher_regression.py", "--schema", ROOT / "private/work/g6p340/rl/schema.json", "--python-zip", z, "--candidate", z, env=env)
        print(r.strip().splitlines()[-1])
        with tarfile.open(self.dist / LINUX) as f:
            need(all(f.getmember("Rayman3HDRecompiled-Linux/" + n).mode & 0o777 == 0o755 for n in ("Play.sh", "Settings.sh", "bin/r3hd")), "modes")
        # nothing made from the game, in no archive at any depth of one
        from pack_setup import forbidden
        for n in ASSETS:
            p = self.dist / n
            if n.endswith((".zip", ".apk")):
                with zipfile.ZipFile(p) as f:
                    bad = [(i.filename, w) for i in f.infolist() if not i.is_dir() and (w := forbidden(i.filename, f.read(i)))]
            elif n.endswith(".gz"):
                with tarfile.open(p) as f:
                    bad = [(i.name, w) for i in f if i.isfile() and (w := forbidden(i.name, f.extractfile(i).read()))]
            else:
                bad = []
            need(not bad, bad)
        with zipfile.ZipFile(self.dist / SWITCH) as f:
            nro = f.read("Rayman3HD-Switch-setup/app/program/r3hd.nro")
        with zipfile.ZipFile(self.dist / APK) as f:
            so = f.read("lib/arm64-v8a/libr3hd.so")
            need("lib/arm64-v8a/libdxcompiler.so" in f.namelist() and "assets/shader_pack.txt" in f.namelist(), "APK without the shader compiler")
        for n, d in (("Switch", nro), ("Android", so)):
            need(b"build_rev=v2.0.0 " in d and b"v2.0.0-rc" not in d and b"g6p33" not in d, f"{n}: the program does not name itself v2.0.0")
        print("parity, names, versions, contents: right")

    def install(self):
        home0 = self.work / "installs"
        old = OLD / "Rayman3HDRecompiled-1.8.0-windows-x64-setup.exe"

        def folders(name):
            top = home0 / name
            need(not top.exists(), f"{top} exists")
            for d in ("home", "startmenu", "desktop"):
                (top / d).mkdir(parents=True)
            return top, top / "home"

        def setup(exe, name, *more, ok=True):
            top = home0 / name
            return self.run(f"setup_{name}_{'old' if exe == old else 'new'}{'' if ok else '_refused'}", exe, "/VERYSILENT", "/SUPPRESSMSGBOXES", "/R3HDTEST=1", f"/DIR={top / 'home'}",
                            f"/STARTMENUDIR={top / 'startmenu'}", f"/DESKTOPDIR={top / 'desktop'}", *more, ok=ok)

        def tool(home, name, *a):
            return self.run(name, home / "app/python/python.exe", "-B", home / "app/tools" / a[0], *a[1:])

        def dry(home, name):
            return self.run(name, "powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", home / "app/tools/play.ps1", "-UserHome", home, "-DryRun")

        def version(home):
            return json.loads((home / "installer.json").read_bytes())["version"]

        new = self.dist / SETUP
        _, home = folders("upgrade")
        setup(old, "upgrade", f"/PACKAGE={SOURCE}", "/PRESET=hdplus")
        save, mod = home / "profiles/default/user/test_save.bin", home / "mods/marker.txt"
        for p, b in ((save, b"save of 1.8.0"), (mod, b"mod of 1.8.0")):
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(b)
        tool(home, "upgrade_prefs", "r3hd_installer.py", "set-preferences", "--home", home, "--set", "controller_prompts=playstation", "frame_rate_limit=120", "render_scale=1.5")
        tool(home, "upgrade_mod", "r3hd_mods.py", "import", TURKISH, "--home", home, "--enable")
        settings = (home / "settings.json").read_bytes()
        setup(new, "upgrade")
        need(version(home) == VERSION and save.read_bytes() == b"save of 1.8.0" and mod.read_bytes() == b"mod of 1.8.0" and (home / "settings.json").read_bytes() == settings, "upgrade changed something of the player")
        need("tr.full.dev" in tool(home, "upgrade_mods", "r3hd_mods.py", "arrange", "tr.full.dev=on", "--rows", "--home", home), "the mod is gone")
        tool(home, "upgrade_verify", "r3hd_installer.py", "verify", "--home", home)
        need("filter=aniso16 edges=corrected" in dry(home, "upgrade_dry"), "HD+ after the upgrade")
        need(setup(old, "upgrade", ok=False) != 0 and version(home) == VERSION, "an older setup was not refused")
        tool(home, "upgrade_verify2", "r3hd_installer.py", "verify", "--home", home)
        self.run("upgrade_uninstall", home / "unins000.exe", "/VERYSILENT", "/SUPPRESSMSGBOXES")
        need(save.is_file() and mod.is_file() and (home / "settings.json").is_file(), "uninstalling took something of the player")
        print("1.8.0 to 2.0.0: saves, mods and settings stay; 1.8.0 over it is refused; uninstalled")
        _, home = folders("fresh")
        setup(new, "fresh", f"/PACKAGE={SOURCE}", "/PRESET=vanilla")
        tool(home, "fresh_verify", "r3hd_installer.py", "verify", "--home", home)
        need(version(home) == VERSION and "filter=original edges=original" in dry(home, "fresh_dry"), "fresh installation")
        need(all(any(sha(p) == sha(BUILD / n) for p in home.rglob(n) if "content" not in p.parts) for n in ("r3hd.exe", "rexruntime.dll", "rexgpu-xenos.dll")), "installed programs")
        self.run("fresh_uninstall", home / "unins000.exe", "/VERYSILENT", "/SUPPRESSMSGBOXES")
        need(not (home / "app").exists() and not (home / "bin").exists(), "left after uninstalling")
        print("fresh installation: verified, starts with Vanilla, uninstalled")
        for p in home0.iterdir():   # made by this step; the game inside is a copy
            shutil.rmtree(p, ignore_errors=True)

    def sums(self):
        there = {p.name for p in self.dist.iterdir()} - {"SHA256SUMS.txt"}
        need(there == set(ASSETS), f"files of the release: {sorted(there ^ set(ASSETS))}")
        rows = [(sha(self.dist / n), n) for n in ASSETS]
        (self.dist / "SHA256SUMS.txt").write_bytes("".join(f"{s}  {n}\n" for s, n in rows).encode())
        for s, n in rows:
            print(f"{(self.dist / n).stat().st_size:>12} {s} {n}")


def main():
    if len(sys.argv) < 3 or not set(sys.argv[2:]) <= {"windows", "linux", "ports", "checks", "install", "sums", "signed", "corrected", "final"}:
        sys.exit(__doc__)
    c = Candidate(Path(sys.argv[1]).resolve())
    for step in sys.argv[2:]:
        getattr(c, step)()
        print(f"G6P340_RC {step} PASS", flush=True)


if __name__ == "__main__":
    main()
