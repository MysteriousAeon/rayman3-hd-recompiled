#!/usr/bin/env python3
"""G6-P199 (D-421): the Settings window's Frame Rate Limit and Frame Generation controls (native UI, private desktop).

Drives the built Settings launcher (private/work/launcher/r3hd_launcher.exe) with --ui-test on a desktop of its own
(never the person's desktop; the m30_launcher_regression.py path), on engine-made synthetic installations (fixture
payload, no game data). Checks: the slider (G6-P199 continuation: no 302-entry drop-down) offers 60..360 and then
Unlimited as its last position with Frame Generation off and only 120..360 with it on; its entry box always shows the
value the bar shows; arrow keys and the box's Up / Down step exactly 1 FPS, Home / End reach the ends; a typed value is
chosen with Enter or Tab, clamped to the offered range, "Unlimited" accepted only where offered, anything else refused
with a status line and Escape restores the box; a stored limit outside that range is kept and shown as 120; turning Frame Generation off returns to it;
Unlimited is not offered with Frame Generation on; choices are saved as the engine's preferences and survive a reload;
the defaults store nothing; a v1.5.0 settings file with Frame Generation on opens as On / 120; a damaged stored limit
opens as 60 and the next save drops it; Turkish labels; no overlap or clipped text at 96 / 120 / 144 DPI.

usage: g6p199_settings_ui_test.py [--keep DIR]
"""
import argparse
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import m30_launcher_regression as m30  # noqa: E402
import r3hd_installer as engine  # noqa: E402
import r3hd_settings as rs  # noqa: E402

checks = failures = 0


def check(name, ok, detail=""):
    global checks, failures
    checks += 1
    if not ok:
        failures += 1
        print("FAIL", name, str(detail)[:600])
    else:
        print("PASS", name)


def prefs(home):
    return json.loads((home / "settings.json").read_text(encoding="utf-8")).get("preferences", {})


def write_settings(home, data):
    (home / "settings.json").write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--keep", type=Path)
    a = ap.parse_args()
    if not m30.LAUNCHER.is_file():
        print("the Settings launcher is not built (tools/launcher/build_launcher.bat)")
        return 2
    saved = {k: os.environ.get(k) for k in engine.HOOKS}
    with tempfile.TemporaryDirectory(prefix="r3hd_g6p199_ui_") as tmp:
        t = Path(tmp)
        sys32 = t / "sys32"
        sys32.mkdir()
        for n in engine.VC_RUNTIME:
            (sys32 / n).write_bytes(b"x")
        os.environ.update(R3HD_INSTALL_SYSTEM32=str(sys32), R3HD_INSTALL_FAKE_RUNNING="0", R3HD_INSTALL_FAKE_LAUNCHER="0")
        try:
            home = m30.make_home(t, "home")
            code, d, log, out = m30.ui(home, t, "flow", "\n".join([
                "dump initial", "dpi 120", "dump d120", "dpi 144", "dump d144", "dpi 96",
                "set frame_rate_limit 165", "dump n165",
                "set frame_gen on", "dump fg165",
                "set frame_rate_limit 237", "click save", "reload", "dump saved237",
                "set frame_gen off", "dump native237",
                "set frame_rate_limit 60", "set frame_gen on", "dump fg_from60",
                "click save", "reload", "dump saved_fg_from60",
                "set frame_gen off", "dump back60",
                "set frame_rate_limit unlimited", "click save", "reload", "dump saved_unlimited",
                "set frame_gen on", "dump fg_from_unlimited",
                "set frame_gen off", "set frame_rate_limit 60", "click save", "reload", "dump reset",
                "language tr", "dump tr", "dpi 144", "dump tr144", "dpi 96", "language en",
                "click close", ""]))
            L = "list.frame_rate_limit"
            V = "valueslider.frame_rate_limit"
            check("UI flow ran on a private desktop without failures", code == 0, log[-600:])
            i = d.get("initial", {})
            check("initial: 60 FPS (Original), FG off, 302 values offered",
                  i.get("setting.frame_rate_limit", "").startswith("60 ") and i.get("setting.frame_gen", "").startswith("off")
                  and i.get(L) == "first=60 last=unlimited count=302 shown=60 FPS (Original)", (i.get(L), i.get("setting.frame_gen")))
            check("initial: a slider of 302 positions (no drop-down), box 60, unit FPS",
                  i.get(V, "").startswith("pos=0 min=0 max=301 enabled=1,1 ") and i.get(V, "").endswith(" box=60 unit=FPS"),
                  i.get(V))
            check("no overlap and no clipped text at 96 / 120 / 144 DPI",
                  all(m30.layout_ok(d.get(k, {})) and d.get(k, {}).get("text_clipped") == "0"
                      for k in ("initial", "d120", "d144")),
                  [(k, d.get(k, {}).get("controls"), d.get(k, {}).get("text_clipped")) for k in ("initial", "d120", "d144")])
            check("FG off: 165 chosen", d.get("n165", {}).get("setting.frame_rate_limit", "").startswith("165 "))
            check("FG on: only 120..360 offered, 165 kept", d.get("fg165", {}).get(L) == "first=120 last=360 count=241 shown=165 FPS",
                  d.get("fg165", {}).get(L))
            s = d.get("saved237", {})
            check("237 + FG on saved and reloaded", s.get("setting.frame_rate_limit", "").startswith("237 ")
                  and s.get("setting.frame_gen", "").startswith("on") and s.get(L, "").endswith("shown=237 FPS"), s.get(L))
            check("FG off: all values offered again, 237 kept (Native237)",
                  d.get("native237", {}).get(L) == "first=60 last=unlimited count=302 shown=237 FPS")
            f = d.get("fg_from60", {})
            check("FG on over a stored 60: shown as 120 FPS, the stored value stays 60",
                  f.get("setting.frame_rate_limit", "").startswith("60 ") and f.get(L, "").endswith("shown=120 FPS"), f.get(L))
            check("FG on over a stored 60: the bar is at its first position (120) and the box says 120",
                  f.get(V, "").startswith("pos=0 min=0 max=240 ") and f.get(V, "").endswith(" box=120 unit=FPS"), f.get(V))
            f = d.get("saved_fg_from60", {})
            check("saved and reloaded: FG on, stored 60 still shown as 120 FPS",
                  f.get("setting.frame_gen", "").startswith("on") and f.get(L, "").endswith("shown=120 FPS"), f.get(L))
            check("FG off again: back to 60 FPS (Original)", d.get("back60", {}).get(L, "").endswith("shown=60 FPS (Original)"))
            check("Unlimited saved and reloaded (FG off): the last position, after 360",
                  d.get("saved_unlimited", {}).get(L, "").endswith("shown=Unlimited")
                  and d.get("saved_unlimited", {}).get(V, "").startswith("pos=301 min=0 max=301 ")
                  and d.get("saved_unlimited", {}).get(V, "").endswith(" box=Unlimited unit="), d.get("saved_unlimited", {}).get(V))
            check("FG on over Unlimited: shown as 120 FPS (what the game runs, not 360), Unlimited not offered",
                  d.get("fg_from_unlimited", {}).get(L) == "first=120 last=360 count=241 shown=120 FPS"
                  and d.get("fg_from_unlimited", {}).get(V, "").endswith(" box=120 unit=FPS")
                  and d.get("fg_from_unlimited", {}).get("setting.frame_rate_limit", "").startswith("unlimited "))
            check("reset (60 FPS, FG off) stores neither preference",
                  "frame_rate_limit" not in prefs(home) and "frame_gen" not in prefs(home)
                  and d.get("reset", {}).get(L, "").endswith("shown=60 FPS (Original)"), prefs(home))
            tr = d.get("tr", {})
            # the dump repeats keys (visible.0 per visible text): the labels are read from its text
            tr_text = (out / "tr.txt").read_text(encoding="utf-8") if (out / "tr.txt").is_file() else ""
            check("Turkish: labels translated, layout clean at 96 and 144 DPI",
                  tr.get(L, "").endswith("shown=60 FPS (Özgün)") and "=Kare Hızı Sınırı\n" in tr_text
                  and tr.get(V, "").endswith(" box=60 unit=FPS")
                  and "=Kare Üretimi (Deneysel)\n" in tr_text
                  and all(m30.layout_ok(d.get(k, {})) and d.get(k, {}).get("text_clipped") == "0" for k in ("tr", "tr144")),
                  (tr.get(L), tr.get("controls"), tr.get("text_clipped"), d.get("tr144", {}).get("text_clipped")))
            i = d.get("initial", {})
            en_text = (out / "initial.txt").read_text(encoding="utf-8") if (out / "initial.txt").is_file() else ""
            check("hover help: Frame Rate Limit (box and label) and Frame Generation, English",
                  i.get("tooltip.frame_rate_limit", "").split(" ", 1)[-1].startswith("A maximum, not a guarantee")
                  and "latency" in i.get("tooltip.frame_gen", "") and i.get("tooltip.frame_gen", "").startswith("tools="),
                  (i.get("tooltip.frame_rate_limit"), i.get("tooltip.frame_gen", "")[:80]))
            check("hover help: the score HUD key's help moved from under its check box to its hover help",
                  "Press F5" in i.get("tooltip.hud_toggle", "") and "=Press F5" not in en_text and "=HUD Toggle (F5)\n" in en_text,
                  i.get("tooltip.hud_toggle"))
            check("hover help in Turkish", "garanti değildir" in tr_text and "gecikmesi" in tr_text, tr_text.count("tooltip."))
            check("left column: score HUD key, limit bar, its box, then Frame Generation; V-Sync stays in Display",
                  "hud_toggle,frame_rate_limit,frame_rate_limit_entry,frame_gen,display" in i.get("settings_tab_order", "")
                  and i.get("settings_tab_order", "").count("frame_gen") == 1 and "display_vsync" in i.get("settings_tab_order", ""),
                  i.get("settings_tab_order"))
            plan = rs.resolve(rs.load_registry(), settings=json.loads((home / "settings.json").read_text(encoding="utf-8")))
            check("after the flow the resolver runs the original 60 FPS", plan["frame_rate"]["mode"] == "original60")

            # D-161 / D-421: the Settings page still fits 1080p at 150 % and 1366 x 768 at 100 % without scrolling (the
            # limit is in the left column), with no overlap or clipped text; English and Turkish.
            code, dw, logw, _ = m30.ui(home, t, "workarea", "dpi 144\nworkarea 0 0 1920 1032\ndump w144\ndpi 96\n"
                                       "workarea 0 0 1366 728\ndump w96\nlanguage tr\ndpi 144\nworkarea 0 0 1920 1032\n"
                                       "dump t144\nlanguage en\nclick close\n")
            for k, (wr, hr) in (("w144", (1920, 1032)), ("w96", (1366, 728)), ("t144", (1920, 1032))):
                x = dw.get(k, {})
                win = x.get("window", "")
                box = [int(v) for v in win.split(" ")[0].split(",")] if win else [0, 0, 99999, 99999]
                check(f"{k}: the window fits a {wr} x {hr} work area without scrolling",
                      code == 0 and box[0] >= 0 and box[1] >= 0 and box[2] <= wr and box[3] <= hr and "scroll=0" in win
                      and m30.layout_ok(x) and x.get("text_clipped") == "0", (win, x.get("controls"), logw[-200:]))

            # The real keyboard path (key-downs posted to the focused control through the dialog manager).
            # Scan codes: E04D right, E04B left, E047 Home, E04F End, E048 up, E050 down, 1C Enter, 0F Tab, 01 Escape.
            code, dk, logk, _ = m30.ui(home, t, "keys", "\n".join([
                "focus setting:frame_rate_limit", "press E04D", "dump r1", "press E04D", "press E04D", "dump r3",
                "press E04B", "dump l1", "press E04F", "dump end", "press E04B", "dump end_left", "press E047", "dump home", "press E049", "dump pgup", "press E051", "dump pgdn",
                "type frame_rate_limit 237", "dump typing", "press 1C", "dump t237",
                "press E048", "dump up", "press E050", "press E050", "dump down2",
                "type frame_rate_limit 400", "press 1C", "dump t400",
                "type frame_rate_limit 12", "press 1C", "dump t12",
                "type frame_rate_limit abc", "press 1C", "dump tabc",
                "type frame_rate_limit unlimited", "press 1C", "dump tunl",
                "type frame_rate_limit 150fps", "press 1C", "dump t150",
                "type frame_rate_limit 999", "press 01", "dump esc",
                "type frame_rate_limit 144", "press 0F", "dump tab144",
                "set frame_gen on", "dump fg144",
                "type frame_rate_limit 90", "press 1C", "dump fg90",
                "type frame_rate_limit unlimited", "press 1C", "dump fgunl",
                "focus setting:frame_rate_limit", "press E04B", "dump fgleft", "press E04F", "dump fgend",
                "set frame_gen off", "set frame_rate_limit 60", "click save", "click close", ""]))
            def val(k):
                return dk.get(k, {}).get("setting.frame_rate_limit", "").split(" ")[0]
            def vs(k):
                return dk.get(k, {}).get(V, "")
            check("keys: the run had no failures", code == 0, logk[-400:])
            check("keys: right arrow on the bar is exactly +1 FPS (60 -> 61 -> 63), left -1",
                  (val("r1"), val("r3"), val("l1")) == ("61", "63", "62") and vs("r3").endswith(" box=63 unit=FPS"),
                  (val("r1"), val("r3"), val("l1"), vs("r3")))
            check("keys: End reaches Unlimited (the position after 360), left from it is 360, Home is 60",
                  (val("end"), val("end_left"), val("home")) == ("unlimited", "360", "60") and vs("end").endswith(" box=Unlimited unit="),
                  (val("end"), val("end_left"), val("home"), vs("end")))
            check("keys: Page Up / Page Down move exactly 10 FPS (60 -> 70 -> 60; as the mouse sensitivity slider)",
                  (val("pgup"), val("pgdn")) == ("70", "60"), (val("pgup"), val("pgdn")))
            check("entry: typing alone changes nothing until Enter", val("typing") == "60" and "focus=entry" in vs("typing")
                  and " box=237 " in vs("typing"), (val("typing"), vs("typing")))
            check("entry: 237 + Enter chooses exactly 237; the bar follows; focus stays in the box",
                  val("t237") == "237" and vs("t237").startswith("pos=177 ") and "focus=entry" in vs("t237")
                  and vs("t237").endswith(" box=237 unit=FPS"), vs("t237"))
            check("entry: Up / Down step exactly 1 FPS (238, then 236)", (val("up"), val("down2")) == ("238", "236"),
                  (val("up"), val("down2")))
            check("entry: 400 becomes the highest number, 360; 12 the lowest, 60",
                  (val("t400"), val("t12")) == ("360", "60") and vs("t400").endswith(" box=360 unit=FPS"),
                  (val("t400"), val("t12")))
            st = dk.get("tabc", {}).get("status", "")
            check("entry: text that is not a value is refused: value kept, box restored, status says what it takes",
                  val("tabc") == "60" and vs("tabc").endswith(" box=60 unit=FPS")
                  and st == "Enter a whole number from 60 to 360, or Unlimited.", (val("tabc"), vs("tabc"), st))
            check("entry: 'unlimited' chooses Unlimited; '150fps' chooses 150",
                  (val("tunl"), val("t150")) == ("unlimited", "150") and vs("tunl").endswith(" box=Unlimited unit="),
                  (val("tunl"), val("t150")))
            check("entry: Escape restores the box without choosing", val("esc") == "150" and vs("esc").endswith(" box=150 unit=FPS"),
                  (val("esc"), vs("esc")))
            check("entry: Tab out of an edited box chooses it (144) and moves on to Frame Generation",
                  val("tab144") == "144" and dk.get("tab144", {}).get("focus") == "frame_gen", (val("tab144"), dk.get("tab144", {}).get("focus")))
            check("FG on: 144 kept; the bar spans 120..360 (241 positions)",
                  val("fg144") == "144" and vs("fg144").startswith("pos=24 min=0 max=240 "), vs("fg144"))
            st = dk.get("fgunl", {}).get("status", "")
            check("FG on: typed 90 becomes 120; typed Unlimited is refused (not offered), 120 kept",
                  (val("fg90"), val("fgunl")) == ("120", "120") and st == "Enter a whole number from 120 to 360.", (val("fg90"), val("fgunl"), st))
            check("FG on: the bar stops at 120 and at 360 (no Unlimited position)",
                  (val("fgleft"), val("fgend")) == ("120", "360") and vs("fgend").endswith(" box=360 unit=FPS"),
                  (val("fgleft"), val("fgend")))
            check("keys flow ends at the defaults: nothing stored", "frame_rate_limit" not in prefs(home) and "frame_gen" not in prefs(home),
                  prefs(home))

            # Unlimited is not a Frame Generation choice: the test's own set is refused (not offered).
            code, d2, log2, _ = m30.ui(home, t, "refuse", "set frame_gen on\nset frame_rate_limit unlimited\ndump r\nclick close\n")
            check("FG on: Unlimited and 90 are not offered", code != 0 and "value not offered: frame_rate_limit=unlimited" in log2
                  and d2.get("r", {}).get("setting.frame_rate_limit", "").startswith("60 "), log2[-300:])
            code, d2, log2, _ = m30.ui(home, t, "refuse90", "set frame_gen on\nset frame_rate_limit 90\nclick close\n")
            check("FG on: 90 is not a position of the slider", code != 0 and "value not offered: frame_rate_limit=90" in log2, log2[-300:])

            # A v1.5.0 settings file with Frame Generation on opens as On / 120 and keeps everything else.
            write_settings(home, {"schema": 3, "preset": "hdplus", "preferences": {"display": "fullscreen", "frame_gen": "on"}})
            code, d3, log3, _ = m30.ui(home, t, "v150", "dump open\nclick close\n")
            o = d3.get("open", {})
            check("v1.5.0 FG on opens as FG On, 120 FPS shown, display kept",
                  code == 0 and o.get("setting.frame_gen", "").startswith("on") and o.get(L, "").endswith("shown=120 FPS")
                  and o.get("setting.display", "").startswith("fullscreen"), (o.get(L), o.get("setting.display")))
            # A damaged stored limit opens as 60 and the next save drops it; other preferences stay.
            write_settings(home, {"schema": 3, "preset": "hdplus", "preferences": {"display_vsync": "on", "frame_rate_limit": "999"}})
            code, d4, log4, _ = m30.ui(home, t, "damaged", "dump open\nset display_vsync off\nset display_vsync on\nclick save\nclick close\n")
            o = d4.get("open", {})
            check("damaged stored limit: opens as 60 FPS (Original), saves without it, V-Sync kept",
                  code == 0 and o.get(L, "").endswith("shown=60 FPS (Original)") and "frame_rate_limit" not in prefs(home)
                  and prefs(home).get("display_vsync") == "on", (o.get(L), prefs(home), log4[-300:]))

            # G6-P199 (D-424): V-Sync is unavailable (shown off, disabled, with its reason) while Frame Generation is
            # above 120 FPS; the person's own choice is kept, saved and shown again at 120 or with FG off.
            Fv = "forced.display_vsync"
            write_settings(home, {"schema": 3, "preset": "hdplus", "preferences": {"display_vsync": "on"}})
            code, d5, log5, out5 = m30.ui(home, t, "vsync", "\n".join([
                "dump open", "set frame_gen on", "dump fg120", "set frame_rate_limit 165", "dump fg165",
                "click save", "reload", "dump saved165", "set frame_rate_limit 120", "dump back120",
                "set frame_rate_limit 360", "dump fg360", "set frame_gen off", "dump fgoff",
                "set frame_gen on", "language tr", "dump tr", "dpi 144", "dump tr144", "dpi 96", "language en",
                "set frame_gen off", "set frame_rate_limit 60", "click save", "click close", ""]))
            def fv(k):
                return d5.get(k, {}).get(Fv, "")
            check("vsync: the run had no failures", code == 0, log5[-400:])
            check("vsync: stored on, FG off: V-Sync checked and available",
                  fv("open").startswith("forced=0 chosen=on checked=1 enabled=1"), fv("open"))
            check("vsync: FG on at 120 FPS (the v1.5.0 path): V-Sync stays checked and available",
                  fv("fg120").startswith("forced=0 chosen=on checked=1 enabled=1"), fv("fg120"))
            check("vsync: FG on at 165 FPS: V-Sync unchecked and disabled, the person's on kept",
                  fv("fg165").startswith("forced=1 chosen=on checked=0 enabled=0"), fv("fg165"))
            note = rs.load_registry()["settings"]["display_vsync"]["forced_when"]["note"]
            check("vsync: the status line says why when V-Sync becomes unavailable",
                  d5.get("fg165", {}).get("status") == "Unsaved changes. " + note, d5.get("fg165", {}).get("status"))
            check("vsync: the reason is hover help over the disabled check box (a tool on its exact rectangle)",
                  fv("fg165").endswith(" tip_rect=1") and note in d5.get("fg165", {}).get("tooltip.display_vsync.forced", ""),
                  (fv("fg165"), d5.get("fg165", {}).get("tooltip.display_vsync.forced")))
            s5 = d5.get("saved165", {})
            check("vsync: saved and reloaded: FG 165 stored with V-Sync on kept, shown off and disabled",
                  s5.get("setting.frame_gen", "").startswith("on ") and s5.get("setting.frame_rate_limit", "").startswith("165 ")
                  and s5.get("setting.display_vsync", "").startswith("on ")
                  and fv("saved165").startswith("forced=1 chosen=on checked=0 enabled=0"), fv("saved165"))
            r = rs.resolve(rs.load_registry(), settings={"schema": 3, "preset": "hdplus", "preferences": {
                "display_vsync": "on", "frame_gen": "on", "frame_rate_limit": "165"}})
            check("vsync: that saved choice launches FG 165 with V-Sync off (the resolver's effective value)",
                  r["frame_rate"]["mode"] == "fg" and r["effective"]["display_vsync"] == "off", r["effective"]["display_vsync"])
            check("vsync: back to 120 FPS: V-Sync checked and available again",
                  fv("back120").startswith("forced=0 chosen=on checked=1 enabled=1"), fv("back120"))
            check("vsync: 360 FPS forced again; FG off restores the choice",
                  fv("fg360").startswith("forced=1 chosen=on checked=0") and fv("fgoff").startswith("forced=0 chosen=on checked=1 enabled=1"),
                  (fv("fg360"), fv("fgoff")))
            tr5 = (out5 / "tr.txt").read_text(encoding="utf-8") if (out5 / "tr.txt").is_file() else ""
            check("vsync: Turkish reason; layout clean at 96 and 144 DPI with V-Sync disabled",
                  "Kare Üretimi 120 FPS'in üzerindeyken V-Sync kapalıdır" in tr5 and fv("tr").startswith("forced=1")
                  and all(m30.layout_ok(d5.get(k, {})) and d5.get(k, {}).get("text_clipped") == "0" for k in ("tr", "tr144")),
                  (fv("tr"), d5.get("tr", {}).get("controls"), d5.get("tr144", {}).get("text_clipped")))
            check("vsync: reset to the defaults (FG off, 60 FPS) keeps only the person's V-Sync on",
                  prefs(home).get("display_vsync") == "on" and "frame_gen" not in prefs(home)
                  and "frame_rate_limit" not in prefs(home), prefs(home))

            # An existing conflicting file opens forced; a save for another change keeps the stored V-Sync on.
            write_settings(home, {"schema": 3, "preset": "hdplus",
                                  "preferences": {"display_vsync": "on", "frame_gen": "on", "frame_rate_limit": "237"}})
            code, d6, log6, _ = m30.ui(home, t, "conflict", "dump open\nset frame_rate_limit 238\nclick save\nreload\n"
                                                           "dump saved\nclick close\n")
            check("conflicting file: opens with V-Sync shown off and disabled, stored on kept through a save",
                  code == 0 and d6.get("open", {}).get(Fv, "").startswith("forced=1 chosen=on checked=0 enabled=0")
                  and {k: prefs(home).get(k) for k in ("display_vsync", "frame_gen", "frame_rate_limit")}
                  == {"display_vsync": "on", "frame_gen": "on", "frame_rate_limit": "238"}
                  and d6.get("saved", {}).get(Fv, "").startswith("forced=1 chosen=on checked=0 enabled=0"),
                  (d6.get("open", {}).get(Fv), prefs(home), log6[-300:]))
            # A v1.5.0 file with FG and V-Sync on: the 120 path, V-Sync available and on, as in v1.5.0.
            write_settings(home, {"schema": 3, "preset": "hdplus", "preferences": {"frame_gen": "on", "display_vsync": "on"}})
            code, d7, log7, _ = m30.ui(home, t, "v150vsync", "dump open\nclick close\n")
            check("v1.5.0 FG on + V-Sync on: opens at 120 FPS with V-Sync checked and available",
                  code == 0 and d7.get("open", {}).get(Fv, "").startswith("forced=0 chosen=on checked=1 enabled=1")
                  and d7.get("open", {}).get(L, "").endswith("shown=120 FPS"), d7.get("open", {}).get(Fv))
            if a.keep:
                a.keep.mkdir(parents=True, exist_ok=True)
                for p in t.glob("ui_*"):
                    shutil.copytree(p, a.keep / p.name, dirs_exist_ok=True)
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
    print(f"G6P199_SETTINGS_UI_TEST {'PASS' if not failures else 'FAIL'} checks={checks} failures={failures}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
