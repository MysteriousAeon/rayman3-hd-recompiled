#!/usr/bin/env python3
"""G6-P199 (D-421): Frame Rate Limit and Frame Generation preferences, from the registry to the runtime plan.

No game process, no launcher window: the registry, the resolver (tools/r3hd_settings.py), the engine's launcher model
(tools/r3hd_installer.py) and the EN / TR catalog, on synthetic settings files in a temporary folder.

Covers: the registry contract (values 60..360 + unlimited, labels, defaults, narrowing, leniency, never installed on),
every limit x Frame Generation combination of frame_rate_plan (exact fractional sources, legacy 120, invalid
combinations), v1.5.0 migration (FG off / on, schema 1 / 2 / 3 files, partial files) and its idempotence, precedence
(stored < explicit), damaged stored values, reset to defaults, settings writes, the NARROW model row and EN / TR text.
G6-P199 (D-424): the Frame Generation / V-Sync rule over every limit x FG x V-Sync combination (V-Sync is effective off
exactly in the generalized "fg" mode; the stored choice is kept and returns), conflicting and v1.5.0 files, explicit
launcher parameters (FG wins), reset, the FORCED model row and its EN / TR note.
"""
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import r3hd_settings as rs  # noqa: E402
import r3hd_ui_locale as locale  # noqa: E402

checks = failures = 0


def check(ok, name):
    global checks, failures
    checks += 1
    if not ok:
        failures += 1
        print("FAIL", name)


reg = rs.load_registry()
S = reg["settings"]
lim = S["frame_rate_limit"]
fg = S["frame_gen"]

# --- registry contract -----------------------------------------------------------------------------------------------
check(lim["values"] == [str(v) for v in range(60, 361)] + ["unlimited"], "limit values are 60..360 and unlimited")
check(lim["value_labels"]["60"] == "60 FPS (Original)" and lim["value_labels"]["237"] == "237 FPS"
      and lim["value_labels"]["unlimited"] == "Unlimited", "limit labels")
check(lim["vanilla"] == lim["hdplus"] == "60" and fg["vanilla"] == fg["hdplus"] == "off", "defaults: 60 FPS, FG off")
check("install_default" not in lim and "install_default" not in fg, "a new installation never stores either")
check(rs.scope(lim) == "preference" and rs.scope(fg) == "preference" and lim["group"] == fg["group"] == "display",
      "both are Display preferences")
check(lim["narrow_when"] == {"frame_gen": {"on": {"from": "120", "to": "360"}}}, "FG on offers 120..360")
check(lim.get("lenient_stored") is True, "a damaged stored limit never refuses the settings file")
check("Experimental" in fg["label"] and "latency" in fg["help"] and "artifact" in fg["help"].lower(),
      "FG stays Experimental and names latency and artifacts")
check("not a guarantee" in lim["help"] and "load the GPU more" in lim["help"] and "original speed" in lim["help"],
      "limit help: output maximum, not game speed, more GPU load")
check("120 to 360" in fg["help"] and "half" in fg["help"] and "V-Sync off" in fg["help"],
      "FG help: 120 to 360 output, renders half, V-Sync off above 120")
for text in (lim["help"], fg["help"]):
    low = text.lower()
    check(not any(w in low for w in ("guaranteed", "zero latency", "no latency", "always", "every pc", "all hardware")),
          "help makes no guarantee claim")
for preset in ("vanilla", "hdplus", "custom"):
    out = rs.resolve(reg, preset=preset)
    check(out["values"]["frame_rate_limit"] == "60" and out["frame_rate"]["mode"] == "original60",
          f"{preset} resolves to the original 60 FPS")

# Registry validation refuses broken definitions.
def refused(mutate):
    raw = json.loads((ROOT / "config/settings/registry.json").read_text(encoding="utf-8"))
    mutate(raw["settings"])
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "registry.json"
        p.write_text(json.dumps(raw), encoding="utf-8")
        try:
            rs.load_registry(p)
        except rs.Refused:
            return True
    return False


# G6-P199 continuation: the value slider and the left column.
check(not refused(lambda s: None), "the shipped registry loads")
check(refused(lambda s: s["frame_gen"].update({"slider": True})), "slider refuses a two-value preference")
check(refused(lambda s: s["frame_rate_limit"].update({"slider": "yes"})), "slider is true or absent")
check(refused(lambda s: s["mouse_sensitivity"].update({"slider": True})), "slider refuses a range setting (D-108 has its own)")
check(refused(lambda s: s["display_vsync"].update({"ui": "left_column"})), "at most two left-column check boxes")
check(refused(lambda s: s["display"].update({"ui": "left_column"})), "at most one left-column drop-down")
check(refused(lambda s: s["frame_rate_limit"]["narrow_when"]["frame_gen"].update({"on": {"from": "360", "to": "120"}})),
      "narrow_when refuses a reversed span")
check(refused(lambda s: s["frame_rate_limit"]["narrow_when"].update({"no_such": {"on": {"from": "120", "to": "360"}}})),
      "narrow_when refuses an unknown setting")
check(refused(lambda s: s["frame_rate_limit"]["numeric_values"].update({"extra": ["400"]})),
      "numeric_values refuses a numeric extra")
check(refused(lambda s: s["frame_rate_limit"]["value_labels"].update({"999": "x"})),
      "numeric_values refuses a label for an unknown value")
check(refused(lambda s: s["frame_rate_limit"].update({"values": ["60"]})), "numeric_values refuses a values list")

# --- frame_rate_plan over every combination ---------------------------------------------------------------------------
for value in lim["values"]:
    for g in ("off", "on"):
        p = rs.frame_rate_plan(value, g)
        env = {k: v for k, v in p["env"].items() if v}
        name = f"plan {value}/{g}"
        check(set(p["env"]) == set(rs.RATE_ENV), name + ": every rate variable decided")
        if g == "off" and value == "60":
            ok = p["mode"] == "original60" and env == {}
        elif g == "off" and value == "unlimited":
            ok = p["mode"] == "native_unlimited" and env == {"R3HD_EXP_NATIVE_FPS": "unlimited",
                                                             "R3HD_EXP_NATIVE_120_SKEL": "on"}
        elif g == "off":
            ok = p["mode"] == "native" and env == {"R3HD_EXP_NATIVE_FPS": value, "R3HD_EXP_NATIVE_120_SKEL": "on"} \
                and p["output_fps"] == p["source_fps"] == value
        elif value == "unlimited" or int(value) <= 120:
            ok = p["mode"] == "fg_legacy120" and env == {"R3HD_EXP_FRAMEGEN": "1"} and p["output_fps"] == "120" \
                and p["source_fps"] == "60" and p["adjusted"] == (value != "120")
        else:
            n = int(value)
            ok = p["mode"] == "fg" and env == {"R3HD_EXP_FRAMEGEN": "hybrid", "R3HD_EXP_FRAMEGEN_OUTPUT_FPS": value,
                                               "R3HD_EXP_NATIVE_120_SKEL": "on"} \
                and float(p["source_fps"]) * 2 == n and p["output_fps"] == value and not p["adjusted"]
        check(ok, name)
check(rs.frame_rate_plan("165", "on")["source_fps"] == "82.5" and rs.frame_rate_plan("237", "on")["source_fps"] == "118.5"
      and rs.frame_rate_plan("240", "on")["source_fps"] == "120" and rs.frame_rate_plan("121", "on")["source_fps"] == "60.5",
      "fractional sources are exact (82.5, 118.5, 120, 60.5)")
check(rs.frame_rate_plan("60", "off")["env"] == {k: "" for k in rs.RATE_ENV}, "Original60 clears every rate variable")


# --- settings files: migration, precedence, damage, reset -------------------------------------------------------------
def resolve_file(data, explicit=None):
    return rs.resolve(reg, settings=data, explicit=explicit or {})


v150_off = {"schema": 3, "preset": "hdplus", "preferences": {"display": "fullscreen", "display_vsync": "on"}}
v150_on = {"schema": 3, "preset": "hdplus", "preferences": {"display": "fullscreen", "frame_gen": "on"}}
schema1 = {"schema": 1, "preset": "custom", "base": "vanilla", "overrides": {"frame_gen": "on", "red_correction": "bypass"}}
schema2 = {"schema": 2, "preset": "vanilla", "preferences": {"frame_gen": "on"}}
partial = {"schema": 3, "preset": "vanilla"}
out = resolve_file(v150_off)
check(out["frame_rate"]["mode"] == "original60" and out["values"]["display_vsync"] == "on",
      "v1.5.0 FG off: original 60 FPS, other preferences unchanged")
out = resolve_file(v150_on)
check(out["frame_rate"]["mode"] == "fg_legacy120" and out["frame_rate"]["env"]["R3HD_EXP_FRAMEGEN"] == "1",
      "v1.5.0 FG on: the same 60 -> 120 Frame Generation (R3HD_EXP_FRAMEGEN=1)")
check(resolve_file(schema1)["frame_rate"]["mode"] == "fg_legacy120" and resolve_file(schema1)["values"]["red_correction"] == "bypass",
      "schema 1 custom file with FG on: 120 FG, its correction kept")
check(resolve_file(schema2)["frame_rate"]["mode"] == "fg_legacy120", "schema 2 file with FG on: 120 FG")
check(resolve_file(partial)["frame_rate"]["mode"] == "original60", "a partial file: original 60 FPS")
# Idempotence: resolving never changes a file, and saving through the engine's writer keeps the same plan.
for name, data in (("v150_off", v150_off), ("v150_on", v150_on), ("schema1", schema1), ("schema2", schema2)):
    before = json.dumps(data, sort_keys=True)
    first = resolve_file(data)["frame_rate"]
    check(json.dumps(data, sort_keys=True) == before, f"{name}: resolving does not modify the settings")
    preset = data["preset"] if data["preset"] != "custom" else "custom"
    written = rs.make_settings(reg, preset, data.get("base") if preset == "custom" else None, [],
                               keep_preferences=rs.preferences_of(reg, data),
                               allow_experimental=data.get("allow_experimental", False))
    again = rs.make_settings(reg, written["preset"], written.get("base"), [],
                             keep_preferences=rs.preferences_of(reg, written))
    check(resolve_file(written)["frame_rate"] == first and written["preferences"] == again["preferences"],
          f"{name}: a save keeps the plan and a second save changes nothing")
    check("frame_rate_limit" not in written["preferences"], f"{name}: migration stores no limit of its own")
# Precedence: the stored preference < an explicit launcher parameter.
stored = {"schema": 3, "preset": "vanilla", "preferences": {"frame_rate_limit": "240"}}
check(resolve_file(stored)["frame_rate"]["mode"] == "native" and resolve_file(stored)["frame_rate"]["output_fps"] == "240",
      "stored 240: Native240")
check(resolve_file(stored, {"frame_rate_limit": "144"})["frame_rate"]["output_fps"] == "144", "explicit 144 wins")
check(resolve_file(stored, {"frame_gen": "on"})["frame_rate"]["mode"] == "fg"
      and resolve_file(stored, {"frame_gen": "on"})["frame_rate"]["source_fps"] == "120", "explicit FG on: 240 from 120")
try:
    resolve_file(stored, {"frame_rate_limit": "500"})
    check(False, "an explicit invalid limit is refused")
except rs.Refused:
    check(True, "an explicit invalid limit is refused")
# FG on keeps the stored limit: turning FG off returns to it.
fg_low = {"schema": 3, "preset": "vanilla", "preferences": {"frame_gen": "on", "frame_rate_limit": "90"}}
check(resolve_file(fg_low)["frame_rate"]["mode"] == "fg_legacy120" and resolve_file(fg_low)["values"]["frame_rate_limit"] == "90",
      "FG on + stored 90: runs as 120 FG and keeps 90")
check(resolve_file(fg_low, {"frame_gen": "off"})["frame_rate"]["output_fps"] == "90", "FG off again: Native90")
# Damaged stored values never stop a launch or touch other settings.
for bad in ("500", "59", "fast", "", "144.5", 144, None, "Unlimited"):
    data = {"schema": 3, "preset": "hdplus", "preferences": {"frame_rate_limit": bad, "display_vsync": "on"}}
    out = resolve_file(data)
    check(out["values"]["frame_rate_limit"] == "60" and out["frame_rate"]["mode"] == "original60"
          and out["values"]["display_vsync"] == "on" and any("frame_rate_limit" in w for w in out["warnings"]),
          f"damaged stored limit {bad!r}: 60 FPS with a warning, other settings kept")
    cleaned = rs.make_settings(reg, "hdplus", None, [], keep_preferences=rs.preferences_of(reg, data))
    check("frame_rate_limit" not in cleaned["preferences"], f"damaged stored limit {bad!r}: the next save drops it")
# Settings writes and reset to defaults.
w = rs.make_settings(reg, "hdplus", None, ["frame_rate_limit=237", "frame_gen=on"])
check(w["preferences"] == {"frame_gen": "on", "frame_rate_limit": "237"} and resolve_file(w)["frame_rate"]["source_fps"] == "118.5",
      "write 237 + FG on: stored as strings, FG 237 from 118.5")
w = rs.make_settings(reg, "hdplus", None, ["frame_rate_limit=unlimited"])
check(resolve_file(w)["frame_rate"]["mode"] == "native_unlimited", "write unlimited: native unlimited")
w = rs.make_settings(reg, "hdplus", None, ["frame_rate_limit=60", "frame_gen=off"])
check(w["preferences"] == {} and resolve_file(w)["frame_rate"]["mode"] == "original60",
      "reset to 60 / off stores nothing (the defaults)")

# --- Frame Generation / V-Sync (G6-P199, D-424) -------------------------------------------------------------------------
vs = S["display_vsync"]
note = vs["forced_when"]["note"]
check(vs["forced_when"] == {"value": "off", "when": {"frame_gen": "on"},
                            "within": {"frame_rate_limit": {"from": "121", "to": "360"}}, "note": note}
      and "120 FPS" in note and "V-Sync off" in note, "registry: V-Sync off while FG is at 121..360 FPS, with its note")
check(vs["vanilla"] == vs["hdplus"] == "off" and "install_default" not in vs, "V-Sync default stays off")
check("turns V-Sync off" in fg["help"] and "Keep V-Sync off" not in fg["help"], "FG help says it turns V-Sync off above 120")
for value in lim["values"]:
    for g in ("off", "on"):
        for v in ("off", "on"):
            out = resolve_file({"schema": 3, "preset": "hdplus",
                                "preferences": {"frame_rate_limit": value, "frame_gen": g, "display_vsync": v}})
            fg_mode = out["frame_rate"]["mode"] == "fg"
            ok = (out["values"]["display_vsync"] == v and out["effective"]["display_vsync"] == ("off" if fg_mode else v)
                  and (("display_vsync" in out["forced"]) == fg_mode)
                  and any(w.startswith("display_vsync:") for w in out["warnings"]) == (fg_mode and v == "on")
                  and all(out["effective"][k] == out["values"][k] for k in out["values"] if k != "display_vsync"))
            check(ok, f"vsync {value}/{g}/{v}: effective V-Sync off exactly in the generalized FG mode, stored kept")
check(not refused(lambda s: None), "the shipped registry with forced_when loads")
check(refused(lambda s: s["display_vsync"]["forced_when"].update({"value": "maybe"})), "forced_when: value must be one of its values")
check(refused(lambda s: s["display_vsync"]["forced_when"].update({"when": {"no_such": "on"}})), "forced_when: unknown setting")
check(refused(lambda s: s["display_vsync"]["forced_when"]["within"]["frame_rate_limit"].update({"from": "360", "to": "121"})),
      "forced_when: reversed span")
check(refused(lambda s: s["display_vsync"]["forced_when"].pop("note")), "forced_when: a note is required")
check(refused(lambda s: s["frame_rate_limit"].update({"forced_when": s["display_vsync"]["forced_when"]})),
      "forced_when: only a two-value preference")
# Existing conflicting files: a launch applies V-Sync off, the file keeps V-Sync on; turning FG off or 120 returns it.
conflict = {"schema": 3, "preset": "hdplus", "preferences": {"display_vsync": "on", "frame_gen": "on", "frame_rate_limit": "237"}}
out = resolve_file(conflict)
check(out["effective"]["display_vsync"] == "off" and out["values"]["display_vsync"] == "on"
      and out["frame_rate"]["mode"] == "fg" and out["frame_rate"]["output_fps"] == "237",
      "conflicting file (V-Sync on + FG 237): FG 237 runs, V-Sync off applies, on stays stored")
before = json.dumps(conflict, sort_keys=True)
written = rs.make_settings(reg, "hdplus", None, [], keep_preferences=rs.preferences_of(reg, conflict))
check(json.dumps(conflict, sort_keys=True) == before and written["preferences"] == conflict["preferences"],
      "conflicting file: resolving and saving keep the stored V-Sync on")
check(resolve_file(conflict, {"frame_gen": "off"})["effective"]["display_vsync"] == "on",
      "FG off restores the stored V-Sync on (Native237 with V-Sync)")
check(resolve_file(conflict, {"frame_rate_limit": "120"})["effective"]["display_vsync"] == "on",
      "FG at 120 restores the stored V-Sync on (the v1.5.0 path generates midpoints with V-Sync on)")
# v1.5.0 files: FG on with V-Sync on is the 120 path and keeps V-Sync exactly as v1.5.0 did.
v150_on_vsync = {"schema": 3, "preset": "hdplus", "preferences": {"frame_gen": "on", "display_vsync": "on"}}
out = resolve_file(v150_on_vsync)
check(out["frame_rate"]["mode"] == "fg_legacy120" and out["effective"]["display_vsync"] == "on" and not out["forced"],
      "v1.5.0 FG on + V-Sync on: the 120 path with V-Sync on, nothing forced")
for name, data in (("schema1", schema1), ("schema2", schema2), ("v150_on", v150_on)):
    check(not resolve_file(data)["forced"], f"{name}: legacy FG migration forces nothing")
# Explicit launcher parameters: FG takes precedence over an explicit V-Sync on.
out = resolve_file({"schema": 3, "preset": "vanilla"}, {"display_vsync": "on", "frame_gen": "on", "frame_rate_limit": "165"})
check(out["effective"]["display_vsync"] == "off" and out["frame_rate"]["mode"] == "fg",
      "explicit -VSync on -FrameGen on -FrameRateLimit 165: FG wins, V-Sync off applies")
# Reset to the defaults: V-Sync off, FG off, 60 FPS store nothing and force nothing.
w = rs.make_settings(reg, "hdplus", None, ["display_vsync=off", "frame_gen=off", "frame_rate_limit=60"])
check(w["preferences"] == {} and not resolve_file(w)["forced"] and resolve_file(w)["effective"]["display_vsync"] == "off",
      "reset to the defaults: nothing stored, nothing forced, V-Sync off")
for preset in ("vanilla", "hdplus", "custom"):
    check(not rs.resolve(reg, preset=preset)["forced"], f"{preset} defaults force nothing")

# --- engine launcher model --------------------------------------------------------------------------------------------
import r3hd_installer as engine  # noqa: E402

with tempfile.TemporaryDirectory() as d:
    home = Path(d)
    (home / "settings.json").write_text(json.dumps(fg_low), encoding="utf-8")
    rows = [line.split("\t") for line in engine.launcher_model(home).splitlines()]
    setting = [r for r in rows if r[0] == "SETTING" and r[1] == "frame_rate_limit"]
    values = [r for r in rows if r[0] == "VALUE" and r[1] == "frame_rate_limit"]
    narrow = [r for r in rows if r[0] == "NARROW"]
    order = [r[1] for r in rows if r[0] == "SETTING"]
    check(len(setting) == 1 and setting[0][-1] == "90", "model: the limit row shows the stored value (90)")
    check(len(values) == 302 and values[0][2:] == ["60", "60 FPS (Original)"] and values[-1][2:] == ["unlimited", "Unlimited"],
          "model: 302 VALUE rows in order")
    check(narrow == [["NARROW", "frame_rate_limit", "frame_gen", "on", "120", "360"]], "model: one NARROW row")
    check([r for r in rows if r[0] == "VALUE_SLIDER"] == [["VALUE_SLIDER", "frame_rate_limit"]],
          "model: the limit is the one VALUE_SLIDER (a slider with an entry box, not a 302-entry list)")
    check(sorted(r[1] for r in rows if r[0] == "LEFT_COLUMN") == ["frame_gen", "frame_rate_limit", "hud_toggle", "subtitle_size"],
          "model: the score HUD key, the subtitle size, the limit and Frame Generation are the left column")
    check(order.index("display_vsync") < order.index("frame_rate_limit") < order.index("frame_gen"),
          "model: V-Sync, Frame Rate Limit, Frame Generation in that order")
    check([r for r in rows if r[0] == "FORCED"] ==
          [["FORCED", "display_vsync", "off", "frame_gen", "on", "frame_rate_limit", "121", "360", note]],
          "model: one FORCED row (V-Sync off while FG is at 121..360)")
    (home / "settings.json").write_text(json.dumps(conflict), encoding="utf-8")
    rows = [line.split("\t") for line in engine.launcher_model(home).splitlines()]
    check([r[-1] for r in rows if r[0] == "SETTING" and r[1] == "display_vsync"] == ["on"],
          "model: a conflicting file shows the stored V-Sync (on) as current; the window shows it forced")

# --- EN / TR ----------------------------------------------------------------------------------------------------------
cat = locale.load()
for text in (lim["label"], lim["help"], fg["label"], fg["help"], "60 FPS (Original)", "Unlimited", note):
    check(text in cat and cat[text]["tr"].strip() and cat[text]["tr"] != text, f"Turkish text for {text[:32]}")
audit = locale.check()
check(not audit["missing"] and not audit["unused"] and not audit["invalid"], "catalog audit clean")

print(f"G6P199_FRAME_RATE_SETTINGS_TEST {'PASS' if not failures else 'FAIL'} checks={checks} failures={failures}")
sys.exit(1 if failures else 0)
