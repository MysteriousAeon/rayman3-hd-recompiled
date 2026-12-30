#!/usr/bin/env python3
"""G6-P205 (D-432): regression of the controller stick deadzones and camera sensitivity. Starts no game, opens no
controller and shows nothing on the person's desktop (the Settings window runs only with --ui-test, on the private
desktop the launcher test path uses; run the whole script under tools/r3hd_isolated_run.py when run by hand, D-425).

  * evidence ties: tools/r3hd_padtune.h's title dead zone (9830) and scale are the constants the title's poll
    sub_822331D8 loads (0x82014B70 = 9830.0f, 0x82014B74 = 100 / 32767), read from the decrypted image when present
  * the inverted camera (G6-P258, D-479) goes the same way: registry, texts, play.ps1, Linux, runtime, launcher list
  * registry: three controller preferences with the header's ranges and defaults (30 / 30 / 100), the same in every
    preset; English and Turkish label and help; engine refuses values outside the range, stores nothing at defaults
  * play.ps1 (source and -DryRun with the built executable and extracted data, read only): parameters, defaults,
    environment variables, test-only switch cleared; a saved custom choice reaches the launch; Linux launcher mirror
  * runtime: tools/r3hd_padtune_patch.py applied to the SDK sources (after the controller map, physical pads only,
    before the merge; the earlier patches' blocks intact), wired into the build chain, present in the built runtime
  * the Settings launcher (private/work/launcher) with --ui-test: the three sliders on the Controller tab, values,
    keyboard steps, hover help, save / reload, Restore controller defaults, English and Turkish layout at 96 / 120 /
    144 DPI, and the Settings page without a Controller heading of its own
usage: r3hd_padtune_regression.py [--keep DIR] [--skip-ui]
"""
import argparse
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
sys.path.insert(0, str(TOOLS))
import r3hd_installer as engine  # noqa: E402
import r3hd_settings as rs  # noqa: E402

SDK = ROOT / "external" / "rexglue-sdk"
BUILD = ROOT / "private" / "work" / "rex" / "out" / "build" / "win-amd64-release"
GAME = Path(os.environ.get("R3HD_GAME_DIR") or ROOT / "private" / "extracted" / "5841123F")
IMAGE = ROOT / "private" / "work" / "default_image.bin"
KEYS = {"controller_camera_sensitivity": ("ControllerCameraSensitivity", "R3HD_PAD_CAMERA", 20, 100, "100"),
        "controller_left_deadzone": ("ControllerLeftDeadzone", "R3HD_PAD_LEFT_DEADZONE", 5, 60, "30"),
        "controller_right_deadzone": ("ControllerRightDeadzone", "R3HD_PAD_RIGHT_DEADZONE", 5, 60, "30")}
INVERT, INVERT_VALUES = "controller_invert_camera", ["off", "horizontal", "vertical", "both"]  # G6-P258 (D-479)
checks, skipped = [], []


def check(name, cond, detail=""):
    checks.append((name, bool(cond)))
    print(f"{'ok  ' if cond else 'FAIL'} {name}" + (f"  ({str(detail)[:600]})" if detail and not cond else ""))


def skip(name, why):
    skipped.append(name)
    print(f"skip {name}  ({why})")


def evidence_checks():
    header = (TOOLS / "r3hd_padtune.h").read_text(encoding="utf-8")
    consts = dict(re.findall(r"inline constexpr int (k\w+) = (\d+);", header))
    for line in re.findall(r"inline constexpr int (.*);", header):
        for part in line.split(","):
            m = re.match(r"\s*(k\w+) = (\d+)", part)
            if m:
                consts[m[1]] = m[2]
    check("header: title dead zone 9830, defaults 30 / 100, ranges 5..60 / 20..100",
          consts.get("kTitleDeadzone") == "9830" and consts.get("kDefaultDeadzone") == "30"
          and consts.get("kMinDeadzone") == "5" and consts.get("kMaxDeadzone") == "60"
          and consts.get("kDefaultCamera") == "100" and consts.get("kMinCamera") == "20"
          and consts.get("kMaxCamera") == "100", consts)
    if not IMAGE.is_file():
        skip("image constants of sub_822331D8", "private/work/default_image.bin is missing")
        return
    img = IMAGE.read_bytes()
    word = lambda va: struct.unpack(">f", img[va - 0x82000000:va - 0x82000000 + 4])[0]  # noqa: E731
    check("image: the poll's dead zone constant 0x82014B70 is 9830.0 (= 30.0 % of 32767)", word(0x82014B70) == 9830.0,
          word(0x82014B70))
    check("image: the poll's scale 0x82014B74 is 100 / 32767 (the 0..100 analog force)",
          abs(word(0x82014B74) - 100.0 / 32767.0) < 1e-9, word(0x82014B74))
    gen = ROOT / "private" / "work" / "rex" / "generated" / "default" / "r3hd_recomp.87.cpp"
    if gen.is_file():
        text = gen.read_text(encoding="utf-8", errors="replace")
        body = text[text.index("DEFINE_REX_FUNC(sub_822331D8)"):]
        body = body[:body.index("DEFINE_REX_FUNC(", 10)]
        check("generated code: sub_822331D8 loads both constants and compares four stick axes against the dead zone",
              "lfs f31,19312(r10)" in body and "lfs f30,19316(r11)" in body
              and body.count("fcmpu cr6,f12,f31") == 4 and body.count("fmuls") >= 4)
    else:
        skip("generated poll routine", "no generated code")


def registry_checks():
    reg = rs.load_registry()
    strings = json.loads((ROOT / "config/settings/ui_strings.json").read_text(encoding="utf-8"))["strings"]
    for key, (param, env, lo, hi, default) in KEYS.items():
        s = reg["settings"].get(key)
        check(f"registry: {key} is a controller preference {lo}..{hi}, default {default} in every preset",
              s is not None and s["group"] == "controller" and s.get("scope") == "preference"
              and s["category"] == "enhancement" and s["range"] == {"min": lo, "max": hi, "unit": "percent"}
              and s["vanilla"] == s["hdplus"] == default and s["launcher"] == param and s["values"][0] == str(lo)
              and s["values"][-1] == str(hi) and "D-432" in s["decision"], s)
        check(f"strings: {key} label and help in English and Turkish",
              s and all(strings.get(s[f], {}).get("en") == s[f] and strings.get(s[f], {}).get("tr")
                        and strings[s[f]]["tr"] != s[f] for f in ("label", "help")))
    s = reg["settings"].get(INVERT) or {}
    check("registry: the inverted camera is a controller preference, off in every preset",
          s.get("group") == "controller" and s.get("scope") == "preference" and s.get("values") == INVERT_VALUES
          and s["vanilla"] == s["hdplus"] == "off" and s["launcher"] == "ControllerInvertCamera", s)
    check("strings: the inverted camera's label, help and values in English and Turkish",
          s and all(strings.get(x, {}).get("en") == x and strings[x].get("tr", x) != x
                    for x in [s["label"], s["help"], *(v for v in s["value_labels"].values() if v != "Off")]))
    check("strings: the Controller tab's heading in English and Turkish",
          strings.get("Sticks and camera", {}).get("tr") == "Analog çubuklar ve kamera")
    data = rs.make_settings(reg, "hdplus")
    check("defaults store nothing (a fresh settings file holds no stick preference)",
          not any(k in json.dumps(data) for k in KEYS), data)
    data = rs.make_settings(reg, "vanilla", pairs=["controller_left_deadzone=12", "ControllerCameraSensitivity=55"])
    out = rs.resolve(reg, settings=data)["values"]
    check("a chosen value is a preference kept under any preset",
          data["preferences"].get("controller_left_deadzone") == "12" and out["controller_left_deadzone"] == "12"
          and out["controller_camera_sensitivity"] == "55" and out["controller_right_deadzone"] == "30", data)
    for bad in ("controller_left_deadzone=4", "controller_right_deadzone=61", "controller_camera_sensitivity=9",
                "controller_camera_sensitivity=101", "controller_left_deadzone=abc", INVERT + "=up"):
        try:
            rs.make_settings(reg, "vanilla", pairs=[bad])
            refused = False
        except rs.Refused:
            refused = True
        check(f"engine refuses {bad}", refused)


def play_checks():
    src = (TOOLS / "play.ps1").read_text(encoding="utf-8")
    test_only = re.search(r"\$testOnly = (.*?)\n\$saved", src, re.S)
    for key, (param, env, lo, hi, default) in KEYS.items():
        check(f"play.ps1: -{param} [{lo}..{hi}] = {default}, mapped to {key} and set as {env}",
              f"[ValidateRange({lo}, {hi})][int]${param} = {default}," in src and f"{param} = '{key}'" in src
              and f"$env:{env} = [string]${param}" in src and test_only and f"'{env}'" in test_only[1]
              and src.index(f"$env:{env} = ") > src.index("foreach ($name in $testOnly)"))
    check("play.ps1: -ControllerInvertCamera, its mapping and variable, cleared before a launch",
          "[ValidateSet('off', 'horizontal', 'vertical', 'both')][string]$ControllerInvertCamera = 'off'," in src
          and f"ControllerInvertCamera = '{INVERT}'" in src and "$env:R3HD_PAD_INVERT = $ControllerInvertCamera" in src
          and test_only and "'R3HD_PAD_INVERT'" in test_only[1]
          and src.index("$env:R3HD_PAD_INVERT = ") > src.index("foreach ($name in $testOnly)"))
    check("play.ps1: the test-only switch R3HD_PADTUNE_TEST is cleared before a launch",
          test_only and "'R3HD_PADTUNE_TEST'" in test_only[1] and "'R3HD_PADTUNE_TEST_DUTY'" in test_only[1])
    linux = (TOOLS / "linux" / "r3hd_play.py").read_text(encoding="utf-8")
    check("Linux launcher mirrors the parameters and variables",
          all(f'"{p}": "{k}"' in linux and f'"{e}": "{p}"' in linux for k, (p, e, *_r) in KEYS.items())
          and f'"ControllerInvertCamera": "{INVERT}"' in linux and '"R3HD_PAD_INVERT": "ControllerInvertCamera"' in linux
          and '"R3HD_PADTUNE_TEST"' in linux and '"R3HD_PADTUNE_TEST_DUTY"' in linux)
    if not (BUILD / "r3hd.exe").is_file() or not (GAME / "Default.xex").is_file():
        skip("play.ps1 dry runs", "the built executable or the extracted data is missing")
        return

    def dry(*args):
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
                            str(TOOLS / "play.ps1"), "-DryRun", "-BinDir", str(BUILD), "-GameDir", str(GAME), *args],
                           capture_output=True, text=True, timeout=300)
        out = r.stdout + r.stderr
        line = next((ln.split(":", 1)[1].strip() for ln in out.splitlines() if ln.startswith("sticks     :")), None)
        return r.returncode, line, out

    code, line, out = dry()
    check("play -DryRun: defaults without settings", code == 0 and line == "left_deadzone=30 right_deadzone=30 camera=100 invert=off",
          out[-400:])
    reg = rs.load_registry()
    with tempfile.TemporaryDirectory(prefix="r3hd_padtune_play_") as tmp:
        f = Path(tmp) / "settings.json"
        f.write_text(json.dumps(rs.make_settings(reg, "hdplus", pairs=[
            "controller_left_deadzone=12", "controller_right_deadzone=45", "controller_camera_sensitivity=60",
            INVERT + "=vertical"])),
            encoding="utf-8")
        code, line, out = dry("-SettingsFile", str(f))
        check("play -DryRun: saved choices reach the launch", code == 0
              and line == "left_deadzone=12 right_deadzone=45 camera=60 invert=vertical", out[-400:])
        code, line, out = dry("-SettingsFile", str(f), "-ControllerCameraSensitivity", "25")
        check("play -DryRun: an explicit parameter wins over the saved choice", code == 0
              and line == "left_deadzone=12 right_deadzone=45 camera=25 invert=vertical", out[-400:])


def runtime_checks():
    import r3hd_padtune_patch as patch
    import r3hd_padmap_patch as padmap
    system = (SDK / "src/input/input_system.cpp").read_text(encoding="utf-8")
    xam = (SDK / "src/kernel/xam/xam_input.cpp").read_text(encoding="utf-8")
    installed = SDK / "include/rex/r3hd_padtune.h"
    check("runtime: installed r3hd_padtune.h equals tools/r3hd_padtune.h",
          installed.is_file() and installed.read_bytes() == (TOOLS / "r3hd_padtune.h").read_bytes())
    check("runtime: GetState applies it once, after the controller map and before the active-pad observation",
          system.count(patch.STATE_TUNE) == 1 and system.count(padmap.STATE_MAP) == 1
          and system.index(padmap.STATE_MAP) < system.index(patch.STATE_TUNE) < system.index(patch.OBSERVE)
          and system.count(patch.OBSERVE) == 1)
    block = patch.STATE_TUNE
    check("runtime: physical pads only, the defaults never applied, the camera time gated by gameplay and Look Mode",
          "!info->synthetic && !r3hd_padtune::Get().Default()" in block
          and "r3hd_mouse::Gameplay(r3hd_mouse::Context()) && !r3hd_mouse::LookMode()" in block
          and "SticksSwapped()" in block and "thumb_ry = ry" in block and "Camera().Apply(user_index, rx" in block)
    check("runtime: the factory logs the configuration once; the D-115 factory block stays whole",
          system.count(patch.FACTORY_LOG) == 1 and system.count(padmap.FACTORY_LOG + padmap.FACTORY_END) == 1
          and system.index(patch.FACTORY_LOG) < system.index(padmap.FACTORY_LOG))
    check("runtime: the hidden-run hook is gated (NONINTRUSIVE + R3HD_PADTUNE_TEST), after the D-115 hook, before M16",
          xam.count(patch.TEST_TUNE) == 1 and xam.count(padmap.TEST_MAP) == 1
          and xam.index(padmap.TEST_MAP) < xam.index(patch.TEST_TUNE) < xam.index(patch.M16_FILTER)
          and 'std::getenv("R3HD_NONINTRUSIVE") && std::getenv("R3HD_PADTUNE_TEST")'
          in (TOOLS / "r3hd_padtune.h").read_text(encoding="utf-8"))
    for f in ("src/input/sdl/sdl_input_driver.cpp", "src/input/mnk/mnk_input_driver.cpp", "src/input/state_merge.cpp"):
        check(f"runtime: {f} is not touched", "padtune" not in (SDK / f).read_text(encoding="utf-8"))
    chain = (TOOLS / "build_milestone8.bat").read_text(encoding="utf-8")
    at = lambda s: chain.find(s)  # noqa: E731
    check("build: the patch replays after the controller map and the mouse, the regression and host test run",
          0 < at("python tools\\r3hd_padmap_patch.py") < at("python tools\\r3hd_mouse_patch.py")
          < at("python tools\\r3hd_padtune_patch.py") < at("python tools\\m2_prepare.py")
          and at("python tools\\r3hd_padtune_regression.py") > at("python tools\\r3hd_padmap_regression.py") > 0
          and "r3hd_padtune_test.cpp" in (TOOLS / "build_r3hd_release_tests.bat").read_text(encoding="utf-8"))
    dll = BUILD / "rexruntime.dll"
    if dll.is_file() and installed.is_file() and dll.stat().st_mtime >= installed.stat().st_mtime:
        data = dll.read_bytes()
        check("runtime: the built runtime carries the configuration and test lines",
              b"R3HD padtune state=" in data and b"R3HD padtune_test push polls=" in data
              and b"R3HD_PAD_LEFT_DEADZONE" in data and b"R3HD_PAD_CAMERA" in data
              and b"R3HD_PAD_INVERT" in data)
    else:
        skip("built runtime strings", "no runtime built after the patch")


def launcher_checks(keep):
    import m30_launcher_regression as m30
    if not m30.LAUNCHER.is_file() or m30.LAUNCHER.stat().st_mtime < (TOOLS / "launcher" / "r3hd_launcher.cpp").stat().st_mtime:
        check("launcher built after its source (tools\\launcher\\build_launcher.bat)", False)
        return
    saved = {k: os.environ.get(k) for k in engine.HOOKS}
    with tempfile.TemporaryDirectory(prefix="r3hd_padtune_ui_") as tmp:
        t = Path(tmp)
        sys32 = t / "sys32"
        sys32.mkdir()
        for n in engine.VC_RUNTIME:
            (sys32 / n).write_bytes(b"x")
        os.environ.update(R3HD_INSTALL_SYSTEM32=str(sys32), R3HD_INSTALL_FAKE_RUNNING="0", R3HD_INSTALL_FAKE_LAUNCHER="0")
        try:
            home = m30.make_home(t, "home")

            def run(name, lines):
                code, d, log, out = m30.ui(home, t, name, "\n".join(lines + ["click close", ""]))
                if keep:
                    shutil.copytree(out, Path(keep) / f"ui_{name}", dirs_exist_ok=True)
                check(f"UI run {name} completed", code == 0, log[-600:])
                return d

            sl = lambda d, k: d.get(f"slider.{k}", "")  # noqa: E731
            d = run("tabs", ["dump settings0", "page pad", "dump pad0", "page keys", "dump keys0",
                             "page pad", "dpi 120", "dump pad120", "dpi 144", "dump pad144", "dpi 96",
                             "language tr", "dump padtr", "dpi 144", "dump padtr144", "dpi 96", "language en",
                             "page settings", "dpi 144", "workarea 0 0 1920 1032", "dump settings144", "dpi 96"])
            p0 = d.get("pad0", {})
            check("Controller tab: three sliders, defaults 30% / 30% / 100%, visible, labelled",
                  sl(p0, "controller_left_deadzone").startswith("pos=25 max=55 visible=1 value=30% label=Left Stick Deadzone")
                  and sl(p0, "controller_right_deadzone").startswith("pos=25 max=55 visible=1 value=30% label=Right Stick Deadzone")
                  and sl(p0, "controller_camera_sensitivity").startswith(f"pos={100 - KEYS['controller_camera_sensitivity'][2]} max={100 - KEYS['controller_camera_sensitivity'][2]} "
                                                                       "visible=1 value=100% label=Camera Sensitivity"),
                  [sl(p0, k) for k in KEYS])
            check("the sliders show only on the Controller tab (not the Settings page, not the Keyboard tab)",
                  all(" visible=0 " in sl(d.get(n, {}), k) for n in ("settings0", "keys0") for k in KEYS),
                  [sl(d.get("settings0", {}), k) for k in KEYS])
            check("Controller tab: the inverted camera is a list of four values, shown as Off",
                  p0.get(f"list.{INVERT}") == "first=off last=both count=4 shown=Off", p0.get(f"list.{INVERT}"))
            check("the inverted camera's list and hover help in Turkish",
                  d.get("padtr", {}).get(f"list.{INVERT}", "").endswith("shown=Kapalı")
                  and "ters çevirir" in d["padtr"].get(f"tooltip.{INVERT}", ""), d.get("padtr", {}).get(f"list.{INVERT}"))
            check("hover help registered for each (English)",
                  all(p0.get(f"tooltip.{k}", "").split(" ", 1)[-1] == rs.load_registry()["settings"][k]["help"]
                      for k in [*KEYS, INVERT]), [p0.get(f"tooltip.{k}") for k in KEYS])
            for n in ("pad0", "pad120", "pad144", "padtr", "padtr144"):
                check(f"Controller tab layout {n}: no overlap, nothing outside, no clipped text",
                      m30.layout_ok(d.get(n, {})) and d.get(n, {}).get("text_clipped", "").startswith("0"),
                      (d.get(n, {}).get("controls"), d.get(n, {}).get("text_clipped")))
            check("Turkish labels and help", sl(d.get("padtr", {}), "controller_left_deadzone").endswith(
                "label=Sol Analog Ölü Bölgesi") and "Kamera" in sl(d.get("padtr", {}), "controller_camera_sensitivity")
                  and "Oynanış" in d.get("padtr", {}).get("tooltip.controller_camera_sensitivity", ""),
                  sl(d.get("padtr", {}), "controller_left_deadzone"))
            s144 = d.get("settings144", {})
            win = s144.get("window", "")
            check("Settings page still fits 1920 x 1032 at 144 DPI without scrolling, clean layout",
                  "scroll=0" in win and m30.layout_ok(s144) and s144.get("text_clipped", "").startswith("0"),
                  (win, s144.get("controls")))

            d = run("edit", ["page pad", "focus setting:controller_left_deadzone", "press E04D", "press E04D",
                             "dump right2", "press E04F", "dump end", "press E047", "dump home",
                             "set controller_left_deadzone 12", "set controller_right_deadzone 45",
                             "set controller_camera_sensitivity 60", f"set {INVERT} vertical", "dump set", "click save", "dump saved"])
            check("keyboard: Right arrow steps exactly 1%, End / Home reach 60% / 5%",
                  " value=32% " in sl(d.get("right2", {}), "controller_left_deadzone")
                  and " value=60% " in sl(d.get("end", {}), "controller_left_deadzone")
                  and " value=5% " in sl(d.get("home", {}), "controller_left_deadzone")
                  and d.get("right2", {}).get("focus") == "controller_left_deadzone",
                  [sl(d.get(n, {}), "controller_left_deadzone") for n in ("right2", "end", "home")])
            st = m30.settings(home)
            check("save: the four choices stored as preferences",
                  st.get("preferences", {}).get("controller_left_deadzone") == "12"
                  and st["preferences"].get("controller_right_deadzone") == "45"
                  and st["preferences"].get(INVERT) == "vertical"
                  and st["preferences"].get("controller_camera_sensitivity") == "60", st.get("preferences"))
            d = run("reload", ["page pad", "dump loaded", "click restorepad", "dump restored", "click save",
                               "dump saved2"])
            ld = d.get("loaded", {})
            check("reload shows the saved values",
                  " value=12% " in sl(ld, "controller_left_deadzone") and " value=45% " in sl(ld, "controller_right_deadzone")
                  and ld.get(f"list.{INVERT}", "").endswith("shown=Up and down")
                  and " value=60% " in sl(ld, "controller_camera_sensitivity"), [sl(ld, k) for k in KEYS])
            rd = d.get("restored", {})
            check("Restore controller defaults puts the sticks and camera back to 30% / 30% / 100%",
                  " value=30% " in sl(rd, "controller_left_deadzone") and " value=30% " in sl(rd, "controller_right_deadzone")
                  and rd.get(f"list.{INVERT}", "").endswith("shown=Off")
                  and " value=100% " in sl(rd, "controller_camera_sensitivity"), [sl(rd, k) for k in KEYS])
            st = m30.settings(home)
            check("saved defaults store nothing", not any(k in json.dumps(st) for k in [*KEYS, INVERT]), st.get("preferences"))
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--keep")
    ap.add_argument("--skip-ui", action="store_true")
    a = ap.parse_args()
    evidence_checks()
    registry_checks()
    play_checks()
    runtime_checks()
    if a.skip_ui:
        skip("launcher UI", "--skip-ui")
    else:
        launcher_checks(a.keep)
    failed = sum(1 for _, ok in checks if not ok)
    print(f"R3HD_PADTUNE_REGRESSION {'PASS' if not failed else 'FAIL'} checks={len(checks)} failures={failed} "
          f"skipped={len(skipped)}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
