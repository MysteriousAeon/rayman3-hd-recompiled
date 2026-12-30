#!/usr/bin/env python3
"""M27 (D-060): resolve the Vanilla / HD+ / Custom presets from config/settings/registry.json.

Precedence, lowest first: the vanilla column -> the preset (or a custom file's base preset) -> a settings
file's overrides (custom only) -> the file's preferences (any preset; M30) -> explicit launcher parameters
(backwards compatibility with play.ps1). Every rule refuses rather than guesses: an unknown preset, key or value,
a newer schema, overrides on a fixed preset, an override of a mandatory setting from a file, a preference that is
not one, or an experimental value without allow_experimental.

M30 (D-067): a setting with "scope": "preference" (display mode, rendering resolution, cursor, save clock) is a
per-installation choice that is the same in every preset. It is stored under "preferences" and kept when the
preset changes. Settings files are written with schema 2; schema 1 files (M27 / M29) stay valid, and a preference
found among a schema 1 file's custom overrides is read as a preference.

M31 (D-068): a preference may carry install_default (written into a brand-new installation's first settings file
only), ui "hidden" (resolved and kept, not shown by the launcher) and requires {other: value} (shown disabled
unless the other setting has that value; the stored value is kept either way).

M32 (D-069): the keyboard map (config/controls/keymap.json) is a preference of its own, outside the visual presets:
a settings file (schema 3) may hold "keyboard": {"layout": L, "keys": {input: [key, key]}} with only the inputs a
person changed. Precedence, highest first: an explicit layout (play.ps1 -KeyLayout; keybind_* in -ExtraArgs win over
everything, in play.ps1) -> the saved keys -> the saved layout -> the keymap's default layout. A saved section that
does not validate never stops a launch or touches the other settings: its layout's (or the default) keys are used and
a warning says why. A new section is refused unless every key is known, not reserved, used once, and every required
input (menu movement, A, B, Start) has a key.

M43 (D-080): "provisional": true marks an HD+ correction the person chose to include before its in-game look (only an
hd_correction whose HD+ value differs from Vanilla); resolving HD+ (or a Custom file on it) then warns that it is
provisional and how to turn it off (-TextureOrient original, or Custom). Vanilla never carries it.

M49 (D-088): the keymap's keyboard-only input "walk" (hold to move slowly) is passed like the pad inputs, with
--mnk_walk_magnitude from the keymap. An input marked "yields" gives its layout keys away to a key a saved section
put on another input (that section was written before the input existed), so an older saved map stays valid.

D-108: "range": {"min": A, "max": B} makes an integer preference (the DualSense trigger strength, a slider in
Settings); load_registry gives it the values "A" ... "B", so files, explicit pairs and play.ps1 carry decimal strings.

D-138: the keymap's "keys" may hold mouse buttons (LMB RMB MMB MB4 MB5: "mouse": true, no scan code). They are bound,
swapped, refused and saved exactly like keys (a button on two inputs is a KEY_CONFLICT); the runtime acts on them only
while the mouse_buttons preference is on. The mouse_camera / mouse_sensitivity preferences are ordinary registry
settings; play.ps1 maps the sensitivity percent p to the runtime's mnk_sensitivity = 2 ** ((p - 50) / 25).

D-115: the controller button map (config/controls/padmap.json) is a preference of its own like the keyboard: a settings
file (schema 4; a file without one is still written as schema 3) may hold "controller": {"buttons": {input: button}}
with only the inputs whose button differs from the original controls. The whole map must stay a bijection of the 14
digital buttons (a button on two inputs is refused: PAD_CONFLICT); the Settings window swaps instead. A stored section
that does not validate never stops a launch or touches the keyboard: the original controls apply and a warning says
why. play.ps1 passes the result as R3HD_PAD_MAP (guest=physical pairs, empty = original controls).
D-116: the analog subset: "controller" may also hold "analog": {input: input} for the two exchanges (left_trigger /
right_trigger, left_stick / right_stick); a trigger only ever takes a trigger and a stick a stick (PAD_KIND), so no
analog value is turned into a button press or back.

G6-P199 (D-421): "slider": true shows a preference's values as a slider with a value box (Settings window, PC Settings
panel). "numeric_values": {"min": A, "max": B, "unit": U, "extra": [...]} makes a preference over the
decimal strings A ... B plus the extra values (the frame rate limit: 60 ... 360 and "unlimited"); labels default to
"N U" and value_labels may name only the exceptions. "narrow_when": {other: {value: {"from": X, "to": Y}}} offers only
the values X ... Y while the other setting has that value (Settings shows the stored value as X until a choice is
made; the stored value is kept). "lenient_stored": true resolves a stored value that is not allowed to the default with
a warning instead of refusing the file. frame_rate_plan() is the one mapping from the frame rate limit and Frame
Generation preferences to the runtime mode and its R3HD_EXP_* variables (play.ps1 applies it).
G6-P199 (D-424): "forced_when": {"value": V, "when": {other: value}, "within": {other2: {"from": X, "to": Y}},
"note": text} makes a two-value preference take V while the other setting has that value and other2 is X ... Y; the
stored value is kept (resolve's "values"), "effective" is what a normal launch applies, "forced" names the rules
that apply now, and the Settings window and the PC Settings panel show the preference as V, disabled, with the note.

usage:
  r3hd_settings.py resolve [--preset P] [--settings FILE] [--explicit KEY=VALUE ...] [--key-layout L]
  r3hd_settings.py write FILE --preset P [--base B] [--set KEY=VALUE ...] [--keep-preferences]
                         [--keyboard LAYOUT [--key INPUT=KEY[,KEY] ...]] [--pad [INPUT=BUTTON ...]]
  r3hd_settings.py describe
Exit codes: 0 resolved / written, 2 refused (reason printed), 1 usage error.
"""
import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REGISTRY = ROOT / "config" / "settings" / "registry.json"
SCHEMA = 1  # the registry's schema
SETTINGS_SCHEMA = 3  # settings files written now (M32: "keyboard"; M30: "preferences"); schema 1 / 2 still read
SETTINGS_READ = (1, 2, 3, 4)
CONTROLLER_SCHEMA = 4  # D-115: a settings file holding a controller section; without one it stays SETTINGS_SCHEMA
SETTINGS_FIELDS = {1: {"schema", "preset", "base", "overrides", "allow_experimental", "comment"}}
SETTINGS_FIELDS[2] = SETTINGS_FIELDS[1] | {"preferences"}
SETTINGS_FIELDS[3] = SETTINGS_FIELDS[2] | {"keyboard"}
SETTINGS_FIELDS[4] = SETTINGS_FIELDS[3] | {"controller"}
KEYMAP = ROOT / "config" / "controls" / "keymap.json"
KEYMAP_SCHEMA = 1
KEYBOARD_FIELDS = {"layout", "keys"}
MOUSE_KEYS = ("LMB", "RMB", "MMB", "MB4", "MB5")  # D-138: the runtime's names (ui/keybinds.cpp)
PADMAP = ROOT / "config" / "controls" / "padmap.json"
PADMAP_SCHEMA = 2  # D-116: analog inputs and the listed actions
CONTROLLER_FIELDS = {"buttons", "analog"}
ANALOG_IDS = ("left_trigger", "right_trigger", "left_stick", "right_stick")
SCOPES = ("preset", "preference")
UI_MODES = ("shown", "hidden", "profile_radios", "left_column")  # G6-P49 (D-303): left_column
FIXED_PRESETS = ("vanilla", "hdplus")
# G6-P176 (D-392): the profile a brand-new home starts with when no explicit choice is given (Windows setup's
# preselection, the portable / RecompLauncher first preparation, Linux setup). Only a new home: an existing
# settings.json, an installation record or an explicit choice always wins. A launch without any settings file still
# resolves to the vanilla column below (the launcher parameter defaults), which this does not change.
FRESH_PRESET = "hdplus"
CATEGORIES = ("mandatory", "platform", "hd_correction", "enhancement", "experimental")


class Refused(Exception):
    def __init__(self, code: str, detail: str):
        super().__init__(f"{code}: {detail}")
        self.code, self.detail = code, detail


def scope(s: dict) -> str:
    return s.get("scope", "preset")


def load_registry(path: Path = REGISTRY) -> dict:
    raw = path.read_bytes()
    reg = json.loads(raw)
    if reg.get("schema") != SCHEMA:
        raise Refused("REGISTRY_SCHEMA", f"registry schema {reg.get('schema')!r}, this resolver reads {SCHEMA}")
    for key, s in reg["settings"].items():
        if "numeric_values" in s:  # G6-P199 (D-421): a drop-down over min..max plus extra values
            r = s["numeric_values"]
            extra = r.get("extra", [])
            if "values" in s or "range" in s or not all(isinstance(r.get(k), int) and not isinstance(r.get(k), bool)
                                                         for k in ("min", "max")) or r["min"] >= r["max"] \
                    or not isinstance(extra, list) or any(not isinstance(v, str) or v.isdigit() for v in extra):
                raise Refused("REGISTRY_INVALID", f"{key}: numeric_values has integer min < max, non-numeric extras "
                                                  "and no values list or range")
            s["values"] = [str(v) for v in range(r["min"], r["max"] + 1)] + list(extra)
            named = s.get("value_labels") or {}
            if not set(named) <= set(s["values"]):
                raise Refused("REGISTRY_INVALID", f"{key}: value_labels name values it does not have")
            unit = r.get("unit", "")
            s["value_labels"] = {v: named.get(v, f"{v} {unit}".strip() if v.isdigit() else v) for v in s["values"]}
        # D-108: "range" {min, max} = an integer preference (a slider); its values are the decimal strings min..max,
        # so it is stored, validated and passed like any other setting.
        if "range" in s:
            r = s["range"]
            if "values" in s or "value_labels" in s or not all(isinstance(r.get(k), int) and not isinstance(r.get(k), bool)
                                                               for k in ("min", "max")) or r["min"] >= r["max"]:
                raise Refused("REGISTRY_INVALID", f"{key}: a range has integer min < max and no values list")
            s["values"] = [str(v) for v in range(r["min"], r["max"] + 1)]
        if s["category"] not in CATEGORIES:
            raise Refused("REGISTRY_INVALID", f"{key}: category {s['category']!r}")
        for preset in FIXED_PRESETS:
            if s[preset] not in s["values"]:
                raise Refused("REGISTRY_INVALID", f"{key}: {preset} value {s[preset]!r} not among {s['values']}")
        if s["category"] == "mandatory" and s["vanilla"] != s["hdplus"]:
            raise Refused("REGISTRY_INVALID", f"{key}: a mandatory setting is the same in every preset")
        if s["category"] == "experimental" and (s["vanilla"] != s["values"][0] or s["hdplus"] != s["values"][0]):
            raise Refused("REGISTRY_INVALID", f"{key}: an experimental setting is off in both fixed presets")
        if scope(s) not in SCOPES:
            raise Refused("REGISTRY_INVALID", f"{key}: scope {scope(s)!r}")
        if scope(s) == "preference" and (s["category"] in ("mandatory", "experimental")
                                         or (s["vanilla"] != s["hdplus"]) != (s.get("follows_profile") is True)
                                         or s.get("hdplus_candidate")):
            raise Refused("REGISTRY_INVALID", f"{key}: a preference is adjustable and the same in every preset, "
                                               "or marked follows_profile (D-549)")
        if "follows_profile" in s and scope(s) != "preference":
            raise Refused("REGISTRY_INVALID", f"{key}: follows_profile is for a preference only")
        if s.get("provisional") is not None and (s["provisional"] is not True or s["category"] != "hd_correction"
                                                 or s["hdplus"] == s["vanilla"] or s.get("hdplus_candidate")):
            raise Refused("REGISTRY_INVALID", f"{key}: provisional marks an HD+ correction that differs from vanilla")
        labels = s.get("value_labels")
        if labels is not None and sorted(labels) != sorted(s["values"]):
            raise Refused("REGISTRY_INVALID", f"{key}: value_labels must name every value exactly")
        # M31 (D-068)
        if "install_default" in s and (scope(s) != "preference" or s["install_default"] not in s["values"]):
            raise Refused("REGISTRY_INVALID", f"{key}: install_default must be one of a preference's values")
        if "preserve_default" in s and (s["preserve_default"] is not True or scope(s) != "preference"):
            raise Refused("REGISTRY_INVALID", f"{key}: preserve_default is true for a preference only")
        if s.get("ui") == "profile_radios" and (s.get("scope") != "preference" or not 2 <= len(s["values"]) <= 3):
            raise Refused("REGISTRY_INVALID", f"{key}: profile radios require a two- or three-value preference")
        if s.get("ui", "shown") not in UI_MODES:
            raise Refused("REGISTRY_INVALID", f"{key}: ui {s.get('ui')!r}")
        for other, value in (s.get("requires") or {}).items():
            o = reg["settings"].get(other)
            if o is None or value not in o["values"] or other == key:
                raise Refused("REGISTRY_INVALID", f"{key}: requires {other}={value!r}")
        if s.get("lenient_stored") is not None and (s["lenient_stored"] is not True or scope(s) != "preference"):
            raise Refused("REGISTRY_INVALID", f"{key}: lenient_stored is true for a preference only")
    for key, value in reg.get("slower_computer", {}).items():  # G6-P284 (D-513): one step, preferences only
        s = reg["settings"].get(key)
        if s is None or scope(s) != "preference" or value not in s["values"]:
            raise Refused("REGISTRY_INVALID", f"slower_computer: {key}={value!r}")
    for key, s in reg["settings"].items():  # G6-P199 (D-421): narrow_when needs both settings' values
        for other, by_value in (s.get("narrow_when") or {}).items():
            o = reg["settings"].get(other)
            if o is None or other == key or not isinstance(by_value, dict) or scope(s) != "preference" \
                    or s.get("range") or len(s["values"]) < 3:
                raise Refused("REGISTRY_INVALID", f"{key}: narrow_when {other!r}")
            for value, span in by_value.items():
                if value not in o["values"] or not isinstance(span, dict) or set(span) != {"from", "to"} \
                        or span["from"] not in s["values"] or span["to"] not in s["values"] \
                        or s["values"].index(span["from"]) > s["values"].index(span["to"]):
                    raise Refused("REGISTRY_INVALID", f"{key}: narrow_when {other}={value!r} {span!r}")
    for key, s in reg["settings"].items():  # G6-P199 (D-424): a value a preference takes while others hold
        f = s.get("forced_when")
        if f is None:
            continue
        ok = (isinstance(f, dict) and set(f) == {"value", "when", "within", "note"} and scope(s) == "preference"
              and len(s["values"]) == 2 and f["value"] in s["values"] and isinstance(f["note"], str) and f["note"]
              and isinstance(f["when"], dict) and len(f["when"]) == 1 and isinstance(f["within"], dict)
              and len(f["within"]) == 1)
        if ok:
            (wk, wv), = f["when"].items()
            (rk, span), = f["within"].items()
            w, r = reg["settings"].get(wk), reg["settings"].get(rk)
            ok = (w is not None and r is not None and key not in (wk, rk) and wv in w["values"]
                  and isinstance(span, dict) and set(span) == {"from", "to"} and span["from"] in r["values"]
                  and span["to"] in r["values"] and r["values"].index(span["from"]) <= r["values"].index(span["to"]))
        if not ok:
            raise Refused("REGISTRY_INVALID", f"{key}: forced_when {f!r}")
    # G6-P49 (D-303): a preference check box under the button prompts. G6-P199 (D-421): also one preference with three
    # or more values (a value slider) and, after it, a second check box: the frame rate limit and frame generation.
    for key, s in reg["settings"].items():
        if s.get("ui") == "left_column" and (scope(s) != "preference" or "range" in s):
            raise Refused("REGISTRY_INVALID", f"{key}: left_column requires a preference that is not a range")
        if s.get("slider") is not None and (s["slider"] is not True or scope(s) != "preference" or "range" in s
                                             or len(s["values"]) < 3):
            raise Refused("REGISTRY_INVALID", f"{key}: slider is true for a preference with three or more values")
    left = [s for s in reg["settings"].values() if s.get("ui") == "left_column"]
    if sum(len(s["values"]) == 2 for s in left) > 2 or sum(len(s["values"]) > 2 for s in left) > 2 \
            or sum(s.get("slider") is True for s in left) > 1:  # G6-P295: and one drop-down (the subtitle size)
        raise Refused("REGISTRY_INVALID", "at most two left-column check boxes, one slider and one drop-down are supported")
    if sum(s.get("ui") == "profile_radios" for s in reg["settings"].values()) > 1:
        raise Refused("REGISTRY_INVALID", "only one profile radio section is supported")
    reg["_sha256"] = hashlib.sha256(raw).hexdigest()
    return reg


def by_launcher(reg: dict) -> dict:
    return {s["launcher"]: k for k, s in reg["settings"].items() if s.get("launcher")}


def parse_pairs(pairs, reg: dict, origin: str) -> dict:
    out = {}
    names = by_launcher(reg)
    for pair in pairs or []:
        if "=" not in pair:
            raise Refused("INVALID_PAIR", f"{origin}: {pair!r} is not KEY=VALUE")
        key, value = pair.split("=", 1)
        key = names.get(key, key)  # launcher parameter names are accepted too
        out[key] = value
    return out


def load_settings_file(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise Refused("SETTINGS_UNREADABLE", f"{path}: {e}")
    if not isinstance(data, dict):
        raise Refused("SETTINGS_INVALID", f"{path}: not a JSON object")
    schema = data.get("schema")
    if schema not in SETTINGS_READ or isinstance(schema, bool):
        code = "SETTINGS_NEWER" if isinstance(schema, int) and schema > max(SETTINGS_READ) else "SETTINGS_INVALID"
        raise Refused(code, f"{path}: schema {schema!r}, this resolver reads {', '.join(map(str, SETTINGS_READ))}")
    unknown = set(data) - SETTINGS_FIELDS[schema]
    if unknown:
        raise Refused("SETTINGS_INVALID", f"{path}: unknown fields {sorted(unknown)}")
    return data


def check_value(reg: dict, key: str, value: str, origin: str) -> dict:
    s = reg["settings"].get(key)
    if s is None:
        raise Refused("UNKNOWN_SETTING", f"{origin}: no setting {key!r} (known: {', '.join(sorted(reg['settings']))})")
    if value not in s["values"]:
        raise Refused("INVALID_VALUE", f"{origin}: {key}={value!r}, allowed {s['values']}")
    return s


# --- a safe start (G6-P281, D-510) ----------------------------------------------------------------------------------
# After two starts in a row that failed because of the graphics, with the same graphics settings, the next starts use
# the basic value of these settings. settings.json is never written: changing one of them, or a day, tries it again.
SAFE_KEYS = ("render_scale", "msaa", "ultrawide", "frame_gen", "edge_smoothing", "picture_scaling")
SAFE_VALUES = {"render_scale": "1"}  # "auto" follows the display; the others' basic value is Vanilla's
SAFE_AFTER, SAFE_SECONDS, SAFE_LOOK_BACK = 2, 24 * 3600, 20
RECORDS_SECONDS = 7 * 24 * 3600
GRAPHICS_FAILURES = ("Graphics device lost", "Unable to create graphics provider", "Unable to create presenter",
                     "Graphics presentation setup failed", "Unable to setup command processor",
                     "DXGI_ERROR_DEVICE_REMOVED", "VK_ERROR_DEVICE_LOST", "D3D12 device removed")
LOST_CARD = ("Graphics device lost", "D3D12 device removed", "DXGI_ERROR_DEVICE_REMOVED")
# Ctrl+C, a closed console, logging off or a polite stop: somebody ended it (Windows 0xC000013A, signals 2 and 15)
ENDED_BY_SOMEONE = (-1073741510, 0xC000013A, -2, -15, 130, 143)


def safe_values(reg: dict) -> dict:
    return {k: SAFE_VALUES.get(k, reg["settings"][k]["vanilla"]) for k in SAFE_KEYS if k in reg["settings"]}


def graphics_key(values: dict) -> str:
    return " ".join(f"{k}={values[k]}" for k in SAFE_KEYS if k in values)


def graphics_failed(session: dict) -> bool:
    """Did this finished session (session.json) fail because of the graphics? It names a graphics failure in its last
    log lines, or it ended badly before the first picture was shown. An ordinary crash while playing is not one, and
    neither is a start that somebody ended or that stopped, without crashing, before the graphics card was asked (a
    missing file, for example): lower graphics would not help there and the message would mislead."""
    if "exit_code" not in session or (session.get("clean_exit") and not session.get("crash_report")):
        return False
    log = session.get("log") if isinstance(session.get("log"), dict) else {}
    text = "\n".join(str(x) for key in ("error_lines", "last_lines") for x in (log.get(key) or []))
    if any(f in text for f in GRAPHICS_FAILURES):
        return True
    if session.get("exit_code") in ENDED_BY_SOMEONE:
        return False
    if session.get("platform") == "linux":  # its log has no stages; the window's pictures are made before the game runs
        return bool(log.get("lines")) and not log.get("swapchain")
    if log.get("last_stage") == "host_start":  # nothing about graphics yet, except when a driver crashes while it is opened
        return bool(session.get("crash_report"))
    return log.get("last_stage") in ("d3d12_adapter", "swapchain_created")


def safe_start(reg: dict, values: dict, sessions: Path, now: float = None) -> dict:
    """{"key", "active"}: whether this start uses the basic graphics. Anything unreadable means no."""
    out = {"key": graphics_key(values), "active": False}
    safe = safe_values(reg)
    if all(values.get(k) == v for k, v in safe.items()):
        return out  # nothing left to lower
    now = time.time() if now is None else now
    failures = 0
    try:
        records = sorted((d / "session.json" for d in Path(sessions).iterdir()), reverse=True)
    except OSError:
        return out
    for f in records[:SAFE_LOOK_BACK]:
        try:
            s = json.loads(f.read_text(encoding="utf-8-sig"))
            old = now - f.stat().st_mtime > SAFE_SECONDS
        except (OSError, ValueError):
            continue
        mark = s.get("safe_graphics") if isinstance(s, dict) else None
        if not isinstance(mark, dict) or s.get("record") == "launcher_only":
            continue
        if mark.get("key") != out["key"] or (old and not failures):
            break
        if mark.get("active"):
            continue  # a start with basic graphics says nothing about the person's own settings
        if not graphics_failed(s):
            break
        failures += 1
        if failures >= SAFE_AFTER:
            out["active"] = True
            break
    return out


def gpu_records(sessions: Path, now: float = None) -> bool:
    """G6-P311 (D-540): did one of the last sessions of this week lose the graphics card? Then Windows keeps records of
    what the card was doing (D3D12 "device removed extended data"); they cost a little speed, so nobody else has them."""
    now = time.time() if now is None else now
    try:
        records = sorted((d / "session.json" for d in Path(sessions).iterdir()), reverse=True)
    except OSError:
        return False
    for f in records[:SAFE_LOOK_BACK]:
        try:
            if now - f.stat().st_mtime > RECORDS_SECONDS:
                return False
            log = json.loads(f.read_text(encoding="utf-8-sig")).get("log")
        except (OSError, ValueError, AttributeError):
            continue
        if isinstance(log, dict) and any(m in str(x) for k in ("error_lines", "last_lines") for x in (log.get(k) or []) for m in LOST_CARD):
            return True
    return False


def resolve(reg: dict, preset: str = None, settings: dict = None, explicit: dict = None,
            key_layout: str = None, keymap: dict = None, padmap: dict = None, sessions: Path = None) -> dict:
    out = resolve_presets(reg, preset, settings, explicit)
    if sessions is not None:
        out["safe_graphics"] = safe_start(reg, out["values"], sessions)
        out["gpu_records"] = gpu_records(sessions)
        if out["safe_graphics"]["active"]:
            out["values"].update({k: v for k, v in safe_values(reg).items() if k not in (explicit or {})})
            out["warnings"].append("graphics: the game failed twice with your graphics settings, so this start uses basic "
                                   "graphics. Your settings are kept; change a graphics setting to use them again.")
    if "frame_rate_limit" in out["values"] and "frame_gen" in out["values"]:
        out["frame_rate"] = frame_rate_plan(out["values"]["frame_rate_limit"], out["values"]["frame_gen"])
        if out["frame_rate"]["adjusted"]:
            out["warnings"].append("frame_rate: " + out["frame_rate"]["note"])
    # G6-P199 (D-424): "values" stay what is stored (a writer keeps them); "effective" is what a normal launch applies.
    out["forced"] = forced(reg, out["values"])
    out["effective"] = dict(out["values"], **{k: f["value"] for k, f in out["forced"].items()})
    for k, f in out["forced"].items():
        if out["values"][k] != f["value"]:
            out["warnings"].append(f"{k}: the stored {out['values'][k]} is kept; {f['value']} applies ({f['note']})")
    km = keymap or load_keymap()
    out["keyboard"] = resolve_keyboard(km, (settings or {}).get("keyboard"), key_layout)
    out["warnings"] += [f"keyboard: {w}" for w in out["keyboard"]["warnings"]]
    pm = padmap or load_padmap(km)
    out["controller"] = resolve_controller(pm, (settings or {}).get("controller"))
    out["warnings"] += [f"controller: {w}" for w in out["controller"]["warnings"]]
    return out


# --- frame rate (G6-P199, D-421) -------------------------------------------------------------------------------------
# The runtime variables a normal launch decides. play.ps1 sets every one of them from frame_rate_plan() (an empty
# value unsets it), so an inherited value never changes a normal launch (-DiagnosticRateEnvironment keeps them).
RATE_ENV = ("R3HD_EXP_FRAMEGEN", "R3HD_EXP_FRAMEGEN_OUTPUT_FPS", "R3HD_EXP_NATIVE_FPS", "R3HD_EXP_NATIVE_120",
            "R3HD_EXP_NATIVE_120_SKEL")
FG_MIN_OUTPUT = 120  # the published 60 -> 120 frame generation; 121 ... 360 are the generalized 2x outputs


def frame_rate_plan(limit: str, frame_gen: str) -> dict:
    """The runtime mode for a frame rate limit (60 ... 360 or unlimited: the output rate) and Frame Generation (off/on).

    Frame Generation off: 60 = the original 60 FPS presentation (nothing set); 61 ... 360 = native rendering at that
    cap; unlimited = uncapped native rendering. Skeletal interpolation is on for native rendering, as accepted in
    G6-P196/G6-P197. Frame Generation on: 121 ... 360 = the generalized 2x path (native source = output / 2, exact
    half-FPS values such as 82.5, never rounded); 120 = the published v1.5.0 60 -> 120 path. A limit below 120 or
    unlimited is not a Frame Generation output: it runs as the 120 path (the lowest, the v1.5.0 behaviour) and says so;
    the stored limit is kept, so turning Frame Generation off returns to it."""
    fg = frame_gen == "on"
    unlimited = limit == "unlimited"
    n = None if unlimited else int(limit)
    env = {k: "" for k in RATE_ENV}
    plan = {"limit": limit, "frame_gen": "on" if fg else "off", "adjusted": False, "note": ""}
    if not fg:
        if unlimited:
            env.update(R3HD_EXP_NATIVE_FPS="unlimited", R3HD_EXP_NATIVE_120_SKEL="on")
            plan.update(mode="native_unlimited", output_fps="unlimited", source_fps="unlimited")
        elif n == 60:
            plan.update(mode="original60", output_fps="60", source_fps="60")
        else:
            env.update(R3HD_EXP_NATIVE_FPS=str(n), R3HD_EXP_NATIVE_120_SKEL="on")
            plan.update(mode="native", output_fps=str(n), source_fps=str(n))
    elif unlimited or n <= FG_MIN_OUTPUT:
        env.update(R3HD_EXP_FRAMEGEN="1")
        plan.update(mode="fg_legacy120", output_fps="120", source_fps="60")
        if limit != str(FG_MIN_OUTPUT):
            plan.update(adjusted=True, note=f"limit {limit} is not a Frame Generation output; Frame Generation uses "
                                            f"{FG_MIN_OUTPUT} FPS (60 FPS rendered)")
    else:
        env.update(R3HD_EXP_FRAMEGEN="hybrid", R3HD_EXP_FRAMEGEN_OUTPUT_FPS=str(n), R3HD_EXP_NATIVE_120_SKEL="on")
        plan.update(mode="fg", output_fps=str(n), source_fps=str(n // 2) if n % 2 == 0 else f"{n // 2}.5")
    plan["env"] = env
    return plan


def forced(reg: dict, values: dict) -> dict:
    """G6-P199 (D-424): the preferences a forced_when rule sets now, {key: {"value", "stored", "note"}}: V-Sync is off
    while Frame Generation is on and the frame rate limit is 121 ... 360, exactly frame_rate_plan's generalized "fg"
    mode, whose midpoints need V-Sync off (g6p182_framegen.h). The 120 path (also below 120 and unlimited with Frame
    Generation) generates midpoints with V-Sync on, as v1.5.0 did, so V-Sync stays the person's choice there."""
    out = {}
    for key, s in reg["settings"].items():
        f = s.get("forced_when")
        if not f or key not in values:
            continue
        (wk, wv), = f["when"].items()
        (rk, span), = f["within"].items()
        r = reg["settings"][rk]["values"]
        v = values.get(rk)
        if values.get(wk) == wv and v in r and r.index(span["from"]) <= r.index(v) <= r.index(span["to"]):
            out[key] = {"value": f["value"], "stored": values[key], "note": f["note"]}
    return out


def resolve_presets(reg: dict, preset: str = None, settings: dict = None, explicit: dict = None) -> dict:
    settings = settings or {}
    explicit = explicit or {}
    file_preset = settings.get("preset")
    if preset and file_preset and preset != file_preset:
        raise Refused("PRESET_CONFLICT", f"--preset {preset} but the settings file says {file_preset}")
    name = preset or file_preset or "vanilla"
    if name not in FIXED_PRESETS + ("custom",):
        raise Refused("UNKNOWN_PRESET", f"{name!r}: vanilla, hdplus or custom")
    overrides = settings.get("overrides") or {}
    if not isinstance(overrides, dict):
        raise Refused("SETTINGS_INVALID", "overrides must be an object")
    preferences = settings.get("preferences") or {}
    if not isinstance(preferences, dict):
        raise Refused("SETTINGS_INVALID", "preferences must be an object")
    base = settings.get("base")
    if name in FIXED_PRESETS:
        if overrides or base:
            raise Refused("OVERRIDES_NEED_CUSTOM", f"preset {name} is fixed; use preset custom with base {name}")
        base = name
    else:
        base = base or "vanilla"
        if base not in FIXED_PRESETS:
            raise Refused("UNKNOWN_PRESET", f"custom base {base!r}: vanilla or hdplus")
    allow_exp = settings.get("allow_experimental") is True

    values, sources = {}, {}
    for key, s in reg["settings"].items():
        values[key], sources[key] = s["vanilla"], "vanilla"
        if s[base] != s["vanilla"]:
            values[key], sources[key] = s[base], base
    for key, value in overrides.items():
        s = check_value(reg, key, value, "settings file")
        if s["category"] == "mandatory":
            raise Refused("MANDATORY_SETTING", f"settings file: {key} is not a preference ({s['why']})")
        if s["category"] == "experimental" and value != s["values"][0] and not allow_exp:
            raise Refused("EXPERIMENTAL_NOT_ALLOWED", f"settings file: {key}={value} needs allow_experimental")
        # A schema 1 (M27 / M29) custom file keeps its preferences here; they are read as preferences.
        values[key], sources[key] = value, "preference" if scope(s) == "preference" else "custom"
    warnings, diagnostic = [], []
    for key, value in preferences.items():
        s = reg["settings"].get(key)
        if s is not None and s.get("lenient_stored") and value not in s["values"]:
            # G6-P199 (D-421): a damaged stored value of a lenient preference never stops a launch
            warnings.append(f"{key}: the stored value {value!r} is not allowed; {s['vanilla']} is used")
            continue
        s = check_value(reg, key, value, "settings file preferences")
        if scope(s) != "preference":
            raise Refused("NOT_A_PREFERENCE", f"settings file: {key} belongs to the preset (choose it in Custom)")
        values[key], sources[key] = value, "preference"
    for key, value in explicit.items():
        s = check_value(reg, key, value, "launcher")
        if value != values[key]:
            values[key], sources[key] = value, "explicit"
        if value in s.get("diagnostic_values", []):
            diagnostic.append(key)
            warnings.append(f"{key}={value} is a diagnostic launch, not a preset choice ({s['why']})")
    for key, s in reg["settings"].items():
        if s.get("hdplus_candidate") and base == "hdplus" and values[key] == s["hdplus"]:
            warnings.append(f"{key}: HD+ keeps {s['hdplus']} until its validation passes ({s.get('validation', '')})")
        if s.get("provisional") and base == "hdplus" and values[key] == s["hdplus"]:
            warnings.append(f"{key}: {s['hdplus']} in HD+ is provisional, not yet checked in the game; "
                            f"-{s['launcher']} {s['vanilla']} (or Custom) turns it off")
    if name == "custom" and "custom" not in sources.values():
        # D-090: a Custom file whose overrides are only preferences (e.g. the M48-P gameplay subtitles written as a
        # Custom override on HD+) chooses nothing of its own: it is its base preset.
        name = base
    label = name
    if name in FIXED_PRESETS and any(sources[k] == "explicit" and values[k] != reg["settings"][k][name]
                                     and scope(reg["settings"][k]) == "preset" for k in values):
        label = f"{name}+explicit"
    return {"preset": name, "base": base, "label": label, "values": values, "sources": sources,
            "diagnostic": diagnostic, "warnings": warnings, "registry_sha256": reg["_sha256"], "schema": SCHEMA}


# --- keyboard map (M32, D-069) -------------------------------------------------------------------------------------

def load_keymap(path: Path = KEYMAP) -> dict:
    """config/controls/keymap.json, checked as strictly as the registry: every layout must itself be a valid map."""
    raw = path.read_bytes()
    km = json.loads(raw)
    if km.get("schema") != KEYMAP_SCHEMA:
        raise Refused("KEYMAP_SCHEMA", f"keymap schema {km.get('schema')!r}, this resolver reads {KEYMAP_SCHEMA}")
    groups = [g["key"] for g in km["groups"]]
    ids = [i["id"] for i in km["inputs"]]
    if len(set(ids)) != len(ids) or any(i["group"] not in groups for i in km["inputs"]):
        raise Refused("KEYMAP_INVALID", "inputs: duplicate id or unknown group")
    for k in km["keys"]:  # D-138: a mouse button is marked "mouse": true and has no scan code; a keyboard key needs scans
        if "mouse" in k:
            if k["mouse"] is not True or k["name"] not in MOUSE_KEYS or "scan" in k:
                raise Refused("KEYMAP_INVALID", f"keys: {k['name']!r}: a mouse button is one of {', '.join(MOUSE_KEYS)}, "
                                                "marked mouse true, with no scan code")
        elif not isinstance(k.get("scan"), list) or not k["scan"]:
            raise Refused("KEYMAP_INVALID", f"keys: {k['name']!r}: a keyboard key needs scan codes")
    names, scans = [k["name"] for k in km["keys"]], [s for k in km["keys"] for s in k.get("scan", [])]
    if len(set(names)) != len(names) or len(set(scans)) != len(scans):
        raise Refused("KEYMAP_INVALID", "keys: duplicate name or scan code")
    for s in scans:
        if not (len(s) in (2, 4) and int(s, 16) >= 0 and (len(s) == 2 or s.startswith("E0"))):
            raise Refused("KEYMAP_INVALID", f"keys: scan code {s!r}")
    if not set(km["reserved"]) <= set(names) or not set(km["required"]) <= set(ids):
        raise Refused("KEYMAP_INVALID", "reserved keys and required inputs must be known")
    for key, target in km["fallbacks"].items():
        if key not in names or key in km["reserved"] or target not in ids:
            raise Refused("KEYMAP_INVALID", f"fallback {key} -> {target}")
    if km["default_layout"] not in km["layouts"]:
        raise Refused("KEYMAP_INVALID", f"default layout {km['default_layout']!r}")
    walk = km.get("walk_magnitude", 0.5)
    if not isinstance(walk, (int, float)) or isinstance(walk, bool) or not 0.1 <= walk <= 1.0:
        raise Refused("KEYMAP_INVALID", f"walk_magnitude {walk!r}: a number from 0.1 to 1.0")
    if any(i.get("yields") and i["id"] in km["required"] for i in km["inputs"]):
        raise Refused("KEYMAP_INVALID", "a required input cannot yield its keys")
    km["_names"] = names
    km["_mouse"] = [k["name"] for k in km["keys"] if k.get("mouse")]
    km["_labels"] = {k["name"]: k.get("label", k["name"]) for k in km["keys"]}
    km["_ids"] = ids
    for share in km.get("shared_keys", []):
        if (set(share) != {"key", "inputs"} or share["key"] not in names
                or share["key"] in km["reserved"] or len(share["inputs"]) != 2
                or len(set(share["inputs"])) != 2 or not set(share["inputs"]) <= set(ids)
                or set(share["inputs"]) & set(km["required"])):
            raise Refused("KEYMAP_INVALID", "shared_keys: expected one non-reserved key and two optional inputs")
    for name, layout in km["layouts"].items():
        if set(layout["keys"]) != set(ids):
            raise Refused("KEYMAP_INVALID", f"layout {name}: it must name every input exactly")
        try:
            if not isinstance(layout.get("previous_keys", {}), dict) or not set(layout.get("previous_keys", {})) <= set(ids):
                raise Refused("KEYMAP_INVALID", "previous_keys must name known inputs")
            for input_id, previous in layout.get("previous_keys", {}).items():
                slots(km, previous, f"previous {name} {input_id}")
            check_map(km, {i: slots(km, v, f"layout {name}") for i, v in layout["keys"].items()})
        except Refused as e:
            raise Refused("KEYMAP_INVALID", f"layout {name}: {e.code}: {e.detail}")
    km["_sha256"] = hashlib.sha256(raw).hexdigest()
    return km


def slots(km: dict, value, origin: str) -> list:
    """One input's keys as exactly km['slots'] entries ('' = empty), empties last. Refuses an unknown or reserved
    name, a key named twice for the same input and more keys than slots."""
    if isinstance(value, str):
        value = value.split(",")
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise Refused("KEY_INVALID", f"{origin}: a list of key names is needed, not {value!r}")
    keys = [v.strip() for v in value if v.strip()]
    for k in keys:
        if k not in km["_names"]:
            raise Refused("KEY_UNKNOWN", f"{origin}: {k!r} is not a key the game can read")
        if k in km["reserved"]:
            raise Refused("KEY_RESERVED", f"{origin}: {k} cannot be used ({km['reserved'][k]})")
    if len(set(keys)) != len(keys):
        raise Refused("KEY_REPEATED", f"{origin}: {', '.join(keys)} names a key twice")
    if len(keys) > km["slots"]:
        raise Refused("KEY_TOO_MANY", f"{origin}: at most {km['slots']} keys per input")
    return keys + [""] * (km["slots"] - len(keys))


def input_label(km: dict, input_id: str) -> str:
    i = next(x for x in km["inputs"] if x["id"] == input_id)
    return f"{i['pad']} ({i['action'].split(';')[0].split('.')[0]})"


def shared_key(km: dict, key: str, first: str, second: str) -> bool:
    """Only explicitly documented key/input pairs may share; all other collisions still fail."""
    return any(s["key"] == key and {first, second} == set(s["inputs"])
               for s in km.get("shared_keys", []))


def check_map(km: dict, keys: dict):
    """A complete map: only documented shared pairs; a key for every required input."""
    owner = {}
    for input_id in km["_ids"]:
        for k in keys.get(input_id, []):
            if not k:
                continue
            if k in owner and not shared_key(km, k, owner[k], input_id):
                raise Refused("KEY_CONFLICT", f"{km['_labels'][k]} is used by both {input_label(km, owner[k])} and "
                                              f"{input_label(km, input_id)}")
            owner[k] = input_id
    for input_id in km["required"]:
        if not any(keys.get(input_id, [])):
            raise Refused("KEY_REQUIRED", f"{input_label(km, input_id)} needs a key: {km['required_why']}")


def layout_keys(km: dict, layout: str) -> dict:
    return {i: slots(km, v, f"layout {layout}") for i, v in km["layouts"][layout]["keys"].items()}


def changed_keys(km: dict, layout: str, changes=None) -> dict:
    """A layout plus explicit changes, preserving older overrides through previous_keys (D-120).
    An unchanged "yields" input loses keys used by a change (M49). Not checked: see keyboard_section."""
    if layout not in km["layouts"]:
        raise Refused("KEY_LAYOUT_UNKNOWN", f"{layout!r}: one of {', '.join(km['layouts'])}")
    keys = layout_keys(km, layout)
    for input_id, value in (changes or {}).items():
        if input_id not in keys:
            raise Refused("KEY_INPUT_UNKNOWN", f"{input_id!r} is not an input ({', '.join(km['_ids'])})")
        keys[input_id] = slots(km, value, input_label(km, input_id))
    taken = {k for i in (changes or {}) for k in keys[i] if k}
    # D-120: new authentic defaults must not invalidate an older saved override (e.g. Attack on V).
    # Only corrected, unchanged defaults yield to an explicit conflicting input, using their previous keys.
    for input_id, previous in km["layouts"][layout].get("previous_keys", {}).items():
        if input_id in (changes or {}):
            continue
        if any(k and k in keys[other] and not shared_key(km, k, input_id, other)
               for k in keys[input_id] for other in (changes or {})):
            keys[input_id] = slots(km, previous, f"previous {layout} {input_id}")
    for i in km["inputs"]:
        if i.get("yields") and i["id"] not in (changes or {}) and taken & set(keys[i["id"]]):
            left = [k for k in keys[i["id"]] if k and k not in taken]
            keys[i["id"]] = left + [""] * (km["slots"] - len(left))
    return keys


def keyboard_section(km: dict, layout: str, changes=None) -> dict:
    """The settings file's keyboard section for a layout and the inputs a person set (INPUT -> keys). Only inputs that
    differ from the layout are stored, so the layout's later corrections still reach unchanged inputs; an input that
    only yielded its key (M49) is not stored either. Refuses an unknown layout or input and any map check_map
    refuses."""
    keys = changed_keys(km, layout, changes)
    check_map(km, keys)
    base = layout_keys(km, layout)
    return {"layout": layout, "keys": {i: [k for k in v if k] for i, v in keys.items()
                                       if i in (changes or {}) and v != base[i]}}


def check_keyboard_section(km: dict, section) -> dict:
    """A stored section as keyboard_section would have written it, or Refused."""
    if not isinstance(section, dict) or not set(section) <= KEYBOARD_FIELDS:
        raise Refused("KEYBOARD_INVALID", f"keyboard must be an object with {sorted(KEYBOARD_FIELDS)}")
    changes = section.get("keys") or {}
    if not isinstance(changes, dict):
        raise Refused("KEYBOARD_INVALID", "keyboard.keys must be an object")
    layout = section.get("layout", km["default_layout"])
    if not isinstance(layout, str):  # M32 review: a hand-edited list / object must be refused, not crash
        raise Refused("KEYBOARD_INVALID", f"keyboard.layout must be a layout name, not {layout!r}")
    return keyboard_section(km, layout, changes)


def keyboard_of(km: dict, settings) -> dict:
    """The valid keyboard section of a settings file, or None (absent or not valid)."""
    if not settings or "keyboard" not in settings:
        return None
    try:
        return check_keyboard_section(km, settings["keyboard"])
    except Refused:
        return None


def resolve_keyboard(km: dict, section=None, explicit_layout: str = None) -> dict:
    """The effective map and the runtime's keybind_* arguments. Never refuses a stored section (see the module
    note); an unknown explicit layout is refused."""
    warnings, state = [], "default"
    if explicit_layout is not None and explicit_layout not in km["layouts"]:
        raise Refused("KEY_LAYOUT_UNKNOWN", f"{explicit_layout!r}: one of {', '.join(km['layouts'])}")
    layout, changes = km["default_layout"], {}
    if section is not None:
        try:
            ok = check_keyboard_section(km, section)
            layout, changes, state = ok["layout"], ok["keys"], "saved"
        except Refused as e:
            state = "invalid"
            if isinstance(section, dict) and isinstance(section.get("layout"), str) and section["layout"] in km["layouts"]:
                layout = section["layout"]
            warnings.append(f"saved keys not used ({e.code}: {e.detail}); the {km['layouts'][layout]['name']} "
                            "keys apply")
    if explicit_layout is not None:
        if explicit_layout != layout or changes:
            warnings.append(f"keyboard layout {explicit_layout} chosen for this launch; the saved keys are not used")
        layout, changes, state = explicit_layout, {}, "explicit"
    keys, sources = changed_keys(km, layout, changes), {i: "layout" for i in km["_ids"]}
    for input_id in changes:
        sources[input_id] = "saved"
    used = {k for v in keys.values() for k in v if k}
    effective = {i: [k for k in v if k] for i, v in keys.items()}
    added = []
    for key, target in km["fallbacks"].items():
        if key not in used:
            effective[target].append(key)
            added.append(f"{key}={target}")
    # Every input is named, so no SDK default key survives; an unbound one gets "None", a name the runtime never
    # matches (ParseVirtualKey -> kNone), rather than an empty value.
    args = [f"--keybind_{i}={','.join(effective[i]) or 'None'}" for i in km["_ids"]] + ["--mnk_modifier_keys=true"]
    args.append(f"--mnk_walk_magnitude={km.get('walk_magnitude', 0.5)}")  # M49 (D-088)
    return {"state": state, "layout": layout, "layout_name": km["layouts"][layout]["name"], "keys": keys,
            "sources": sources, "effective": effective, "fallbacks_added": added, "warnings": warnings, "args": args,
            "keymap_sha256": km["_sha256"]}


# --- controller button map (D-115) ----------------------------------------------------------------------------------

def load_padmap(km: dict = None, path: Path = PADMAP) -> dict:
    """config/controls/padmap.json: 14 distinct digital buttons (each a pad input of the keymap) and, D-116, the analog
    inputs (two triggers, two sticks), then the actions the Settings window lists, each naming the input it uses.
    _ids = every input in r3hd_padmap.h's order (buttons, then analog); _kind = button | trigger | stick."""
    km = km or load_keymap()
    raw = path.read_bytes()
    pm = json.loads(raw)
    if pm.get("schema") != PADMAP_SCHEMA:
        raise Refused("PADMAP_SCHEMA", f"padmap schema {pm.get('schema')!r}, this resolver reads {PADMAP_SCHEMA}")
    ids = [b["id"] for b in pm["buttons"]]
    bits = [int(b["bit"], 16) for b in pm["buttons"]]
    vks = [int(b["vk"], 16) for b in pm["buttons"]]
    if len(ids) != 14 or len(set(ids)) != 14 or len(set(bits)) != 14 or len(set(vks)) != 14:
        raise Refused("PADMAP_INVALID", "buttons: 14 distinct ids, bits and virtual keys are needed")
    inputs = {i["id"]: i for i in km["inputs"]}
    if any(b not in inputs or inputs[b].get("keyboard_only") for b in ids):
        raise Refused("PADMAP_INVALID", "buttons: every id must be a pad input of the keymap")
    analog = [a["id"] for a in pm["analog"]]
    if analog != list(ANALOG_IDS) or [a["kind"] for a in pm["analog"]] != ["trigger", "trigger", "stick", "stick"]:
        raise Refused("PADMAP_INVALID", f"analog: {', '.join(ANALOG_IDS)} in this order (two triggers, two sticks)")
    groups = [g["key"] for g in pm["groups"]]
    shown = [a["input"] for a in pm["actions"]]
    if (len(set(shown)) != len(shown) or any(a not in ids + analog for a in shown)
            or any(a["group"] not in groups for a in pm["actions"]) or not {"a", "b", "start"} <= set(shown)):
        raise Refused("PADMAP_INVALID", "actions: distinct inputs of the map, in known groups, Jump / Back / Pause included")
    pm["_ids"] = ids + analog
    pm["_kind"] = {**{b: "button" for b in ids}, **{a["id"]: a["kind"] for a in pm["analog"]}}
    pm["_labels"] = {b["id"]: b["xbox"] if b["xbox"] == b["playstation"] else f"{b['xbox']} / {b['playstation']}"
                     for b in pm["buttons"] + pm["analog"]}
    pm["_actions"] = {**{b: input_label(km, b) for b in ids}, **{a["id"]: pm["_labels"][a["id"]] for a in pm["analog"]}}
    for a in pm["actions"]:
        pm["_actions"][a["input"]] = f"{pm['_labels'][a['input']]} ({a['name']})"
    pm["_shown"] = shown
    pm["_sha256"] = hashlib.sha256(raw).hexdigest()
    return pm


def controller_buttons(pm: dict, changes=None) -> dict:
    """The full map (input -> physical input) with a person's changes applied; refuses an unknown input, a physical
    input of another kind (D-116: a trigger takes a trigger, a stick a stick, a button a button) and a map that is not
    a bijection (PAD_CONFLICT)."""
    buttons = {i: i for i in pm["_ids"]}
    for input_id, button in (changes or {}).items():
        if input_id not in buttons:
            raise Refused("PAD_INPUT_UNKNOWN", f"{input_id!r} is not a controller input ({', '.join(pm['_ids'])})")
        if not isinstance(button, str) or button not in buttons:
            raise Refused("PAD_BUTTON_UNKNOWN", f"{pm['_actions'][input_id]}: {button!r} is not a controller input")
        if pm["_kind"][button] != pm["_kind"][input_id]:
            raise Refused("PAD_KIND", f"{pm['_actions'][input_id]}: {pm['_labels'][button]} is a {pm['_kind'][button]}, "
                                      f"not a {pm['_kind'][input_id]}")
        buttons[input_id] = button
    owner = {}
    for input_id in pm["_ids"]:
        b = buttons[input_id]
        if b in owner:
            raise Refused("PAD_CONFLICT", f"{pm['_labels'][b]} is used by both {pm['_actions'][owner[b]]} and "
                                          f"{pm['_actions'][input_id]}")
        owner[b] = input_id
    return buttons


def controller_section(pm: dict, changes=None) -> dict:
    """The settings file's controller section: only the inputs whose physical input differs from the original
    controls; D-116: the analog exchanges under "analog", written only when there is one."""
    buttons = controller_buttons(pm, changes)
    out = {"buttons": {i: b for i, b in buttons.items() if b != i and pm["_kind"][i] == "button"}}
    analog = {i: b for i, b in buttons.items() if b != i and pm["_kind"][i] != "button"}
    if analog:
        out["analog"] = analog
    return out


def check_controller_section(pm: dict, section) -> dict:
    """A stored section as controller_section would have written it, or Refused."""
    if not isinstance(section, dict) or not set(section) <= CONTROLLER_FIELDS:
        raise Refused("CONTROLLER_INVALID", f"controller must be an object with {sorted(CONTROLLER_FIELDS)}")
    changes = {}
    for field in ("buttons", "analog"):
        part = section.get(field) or {}
        if not isinstance(part, dict):
            raise Refused("CONTROLLER_INVALID", f"controller.{field} must be an object")
        for i in part:  # an unknown input is refused by controller_buttons
            if i in pm["_kind"] and (pm["_kind"][i] == "button") != (field == "buttons"):
                raise Refused("CONTROLLER_INVALID", f"controller.{field}: {i!r} belongs to the other field")
        changes.update(part)
    return controller_section(pm, changes)


def controller_of(pm: dict, settings) -> dict:
    """The valid controller section of a settings file, or None (absent or not valid)."""
    if not settings or "controller" not in settings:
        return None
    try:
        return check_controller_section(pm, settings["controller"])
    except Refused:
        return None


def section_changes(section: dict) -> dict:
    return {**section.get("buttons", {}), **section.get("analog", {})}


def resolve_controller(pm: dict, section=None) -> dict:
    """The effective map and the runtime's R3HD_PAD_MAP. Never refuses a stored section (see the module note)."""
    warnings, state, changes = [], "default", {}
    if section is not None:
        try:
            changes = section_changes(check_controller_section(pm, section))
            state = "saved" if changes else "default"
        except Refused as e:
            state = "invalid"
            warnings.append(f"saved controller buttons not used ({e.code}: {e.detail}); the original controls apply")
    buttons = controller_buttons(pm, changes)
    env = ",".join(f"{i}={b}" for i, b in buttons.items() if b != i)  # the order of r3hd_padmap.h's table
    return {"state": state, "buttons": buttons, "changed": changes, "env": env, "warnings": warnings,
            "padmap_sha256": pm["_sha256"]}


def parse_pad_pairs(pairs) -> dict:
    out = {}
    for pair in pairs or []:
        if "=" not in pair:
            raise Refused("INVALID_PAIR", f"{pair!r} is not INPUT=BUTTON")
        input_id, value = pair.split("=", 1)
        out[input_id] = value
    return out


def parse_key_pairs(pairs) -> dict:
    out = {}
    for pair in pairs or []:
        if "=" not in pair:
            raise Refused("INVALID_PAIR", f"{pair!r} is not INPUT=KEY[,KEY]")
        input_id, value = pair.split("=", 1)
        out[input_id] = value
    return out


def install_defaults(reg: dict) -> dict:
    """M31 (D-068): the preferences a brand-new installation stores (display=fullscreen). Only the engine's first
    settings file of a new home uses them; an existing settings.json, an upgrade or a repair never does."""
    return {k: s["install_default"] for k, s in reg["settings"].items() if "install_default" in s}


def preferences_of(reg: dict, settings: dict) -> dict:
    """The preferences a settings file holds, schema 1 custom overrides included (M30)."""
    out = {}
    if not settings:
        return out
    for key, value in list((settings.get("overrides") or {}).items()) + list((settings.get("preferences") or {}).items()):
        s = reg["settings"].get(key)
        if s is not None and scope(s) == "preference" and value in s["values"]:
            out[key] = value
    return out


def make_settings(reg: dict, preset: str, base: str = None, pairs=None, allow_experimental=False,
                  keep_preferences=None, keyboard=None, controller=None) -> dict:
    """A settings file for a preset (M30, D-067). Preference pairs go to "preferences" in every preset, the other
    pairs to the custom overrides; keep_preferences (the current file's) are carried over unless a pair names them;
    a preference equal to its default is not stored unless preserve_default records an explicit choice. The default is
    the profile's own (D-549: gameplay subtitles are on with HD+), so an Off under HD+ is stored.
    M32: keyboard is a section
    from keyboard_section (or a kept one); the default layout without changes is not stored. D-115: controller is a
    section from controller_section (or a kept one); the original controls are not stored, and only a file that holds
    a controller section is written as schema 4."""
    pairs = parse_pairs(pairs, reg, "write")
    prefs = dict(keep_preferences or {})
    overrides = {}
    for key, value in pairs.items():
        s = reg["settings"].get(key)
        if s is not None and scope(s) == "preference":
            prefs[key] = value
        else:
            overrides[key] = value
    column = (base or "vanilla") if preset == "custom" else preset
    for key in list(prefs):
        check_value(reg, key, prefs[key], "write")
        if prefs[key] == reg["settings"][key].get(column) and not reg["settings"][key].get("preserve_default"):
            del prefs[key]
    data = {"schema": SETTINGS_SCHEMA, "preset": preset}
    if preset == "custom":
        data["base"] = base or "vanilla"
        data["overrides"] = overrides
        if allow_experimental:
            data["allow_experimental"] = True
    elif base or overrides:
        raise Refused("OVERRIDES_NEED_CUSTOM", f"preset {preset} is fixed; use preset custom")
    data["preferences"] = dict(sorted(prefs.items()))
    km = load_keymap()
    if keyboard is not None:
        keyboard = check_keyboard_section(km, keyboard)
        if keyboard["layout"] != km["default_layout"] or keyboard["keys"]:
            data["keyboard"] = keyboard
    pm = load_padmap(km)
    if controller is not None:
        controller = check_controller_section(pm, controller)
        if section_changes(controller):  # D-116: buttons or analog exchanges
            data["schema"] = CONTROLLER_SCHEMA
            data["controller"] = controller
    resolve(reg, settings=data, keymap=km, padmap=pm)  # never persist a file that would not resolve
    return data


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("resolve")
    r.add_argument("--preset")
    r.add_argument("--settings", type=Path)
    r.add_argument("--explicit", nargs="*", default=[])
    r.add_argument("--sessions", type=Path, help="D-510: the play sessions; two failed starts give basic graphics")
    r.add_argument("--key-layout", help="M32: a keyboard layout for this launch (the saved keys are not used)")
    w = sub.add_parser("write")
    w.add_argument("file", type=Path)
    w.add_argument("--preset", required=True)
    w.add_argument("--base")
    w.add_argument("--set", nargs="*", default=[])
    w.add_argument("--allow-experimental", action="store_true")
    w.add_argument("--keep-preferences", action="store_true", help="carry the existing file's preferences over")
    w.add_argument("--keyboard", help="M32: keyboard layout; with --key the inputs changed from it")
    w.add_argument("--key", nargs="*", default=[], help="INPUT=KEY[,KEY]; an empty value unbinds")
    w.add_argument("--pad", nargs="*", help="D-115: INPUT=BUTTON pairs that replace the controller map (none = the "
                                             "original controls); without --pad, --keep-preferences keeps the saved map")
    sub.add_parser("describe")
    a = ap.parse_args()
    try:
        reg = load_registry()
        if a.cmd == "describe":
            for key, s in reg["settings"].items():
                print(f"{key:14} {s['category']:13} {scope(s):10} vanilla={s['vanilla']:9} hdplus={s['hdplus']:9} "
                      f"values={'/'.join(s['values'])} ({s['decision']})")
            return 0
        if a.cmd == "write":
            old = load_settings_file(a.file) if a.file.exists() else None  # replace only a file this resolver reads
            km = load_keymap()
            if a.keyboard:
                keyboard = keyboard_section(km, a.keyboard, parse_key_pairs(a.key))
            elif a.key:
                raise Refused("KEY_LAYOUT_REQUIRED", "--key needs --keyboard LAYOUT")
            else:
                keyboard = keyboard_of(km, old) if a.keep_preferences else None
            pm = load_padmap(km)
            if a.pad is not None:
                controller = controller_section(pm, parse_pad_pairs(a.pad))
            else:
                controller = controller_of(pm, old) if a.keep_preferences else None
            data = make_settings(reg, a.preset, a.base, a.set, a.allow_experimental,
                                 preferences_of(reg, old) if a.keep_preferences else None, keyboard, controller)
            tmp = a.file.with_name(a.file.name + ".tmp")
            tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
            tmp.replace(a.file)
            print(f"R3HD_SETTINGS WRITTEN {a.file} preset={data['preset']}", file=sys.stderr)
            return 0
        settings = load_settings_file(a.settings) if a.settings else None
        out = resolve(reg, a.preset, settings, parse_pairs(a.explicit, reg, "launcher"), a.key_layout, sessions=a.sessions)
    except Refused as e:
        print(json.dumps({"result": "refused", "code": e.code, "detail": e.detail}))
        print(f"R3HD_SETTINGS REFUSED {e.code}: {e.detail}", file=sys.stderr)
        return 2
    print(json.dumps(dict(result="resolved", **out), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
