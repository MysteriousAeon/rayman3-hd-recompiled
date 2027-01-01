#!/usr/bin/env python3
"""Linux launcher for r3hd: the Linux counterpart of tools/play.ps1 (LX-2, E-374).

The Windows features (HD+ preset, combo meter close, gameplay subtitles, DualSense light bar / triggers, mods,
keyboard and controller maps, pacing, ...) are implemented in the runtime and the game host and are switched on by
the launcher through runtime arguments and R3HD_* variables. play.ps1 is that launcher on Windows; without it every
feature stays at its off default, which is what the first native Linux runs showed (`R3HD dualsense light=off`).

This script reuses the same sources of truth, it does not reimplement them:
  * tools/r3hd_settings.py resolve: presets, settings.json, explicit values, the keyboard and controller maps;
  * tools/r3hd_mods.py plan: the verified mod plan (R3HD_MODS_PLAN);
  * the argument and variable mapping of play.ps1 (kept equal by tools/linux/test_r3hd_play.py, which parses it).
Windows-only parts are left out and reported: the work-area window fitting and display-scale conversion, the
installer repair hints, Discord IPC.

LX-4 (E-375): the home layout is play.ps1's (M28): HOME/bin, HOME/data/content, HOME/settings.json, profiles, cache,
sessions and mods; --bin / --game override it. A home prepared by app/tools/r3hd_portable.py (the Linux package, the
same portable layout as the Windows ZIP) is an installed home: the in-game PC Settings panel (F4) then saves through
the same engine (r3hd_installer.py set-preferences), exactly when play.ps1 lets it (D-139), and the 10 newest
sessions are kept (M31). The desktop identity (SDL_APP_ID) matches the desktop entry that --desktop-entry writes.

  python3 tools/linux/r3hd_play.py [--home DIR] [--bin DIR] [--game CONTENT] [--preset hdplus] [--set key=value ...]
  python3 tools/linux/r3hd_play.py ... --dry-run          (prints the plan as JSON; starts nothing)
"""
import argparse
import datetime
import hashlib
import json
import os
import platform
import re
import shutil
import signal
import subprocess
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
XEX_SHA256 = "77a4df54340aebcc79eb0f0053938c03b8efd2efdd3ffee26c00fdfef3c6e8ca"  # play.ps1 $xexSha256
# play.ps1 $settingParams: launcher parameter -> registry key (the parameter names are the play.ps1 variables).
SETTING_PARAMS = {
    "Revisit": "revisit", "Pacing": "pacing", "Display": "display", "Cursor": "cursor", "SaveClock": "save_clock",
    "GameLanguage": "game_language", "Ultrawide": "ultrawide", "FieldOfView": "field_of_view", "Msaa": "msaa", "RenderScale": "render_scale", "LayerCoords": "layer_coords",
    "TextureOrient": "texture_orient", "RedCorrection": "red_correction", "SkyClear": "sky_clear",
    "LitUvScroll": "lit_uv_scroll", "PowerSwirl": "power_swirl", "BeamColor": "beam_color", "LockonColor": "lockon_far_color", "CrownCutout": "crown_cutout", "EnemyOutfits": "enemy_outfits", "SeamlessLoops": "seamless_loops",
    "TextureFilter": "texture_filter", "EdgeSmoothing": "edge_smoothing", "SavingBox": "saving_box",
    "VSync": "display_vsync", "FrameGen": "frame_gen", "FrameRateLimit": "frame_rate_limit", "WindowSize": "window_size", "ComboClose": "combo_close",
    "Diagnostics": "diagnostics", "GameplaySubtitles": "gameplay_subtitles", "SubtitleBackground": "subtitle_background", "SubtitleSize": "subtitle_size", "HudToggle": "hud_toggle", "DiscordPresence": "discord_presence",
    "DualSenseLight": "dualsense_light", "DualSenseTrigger": "dualsense_trigger",
    "DualSenseTriggerStrength": "dualsense_trigger_strength", "DualSenseSpeaker": "dualsense_speaker",
    "DualSenseSpeakerVolume": "dualsense_speaker_volume", "MouseCamera": "mouse_camera",
    "MouseSensitivity": "mouse_sensitivity", "MouseButtons": "mouse_buttons", "ButtonPrompts": "controller_prompts",
    "ControllerCameraSensitivity": "controller_camera_sensitivity", "ControllerInvertCamera": "controller_invert_camera", "ControllerLeftDeadzone": "controller_left_deadzone",
    "ControllerRightDeadzone": "controller_right_deadzone", "ControllerVibration": "controller_vibration", "Brightness": "brightness",
    "PictureScaling": "picture_scaling", "ScaleWhenSlow": "scale_when_slow", "MonoSound": "mono_sound", "BackgroundSound": "background_sound",
}
# play.ps1: `$env:R3HD_X = $Param` for a setting passed through unchanged.
# D-220: R3HD_DISPLAY_VSYNC is read by the Windows D3D12 presenter only. On Linux the preference is applied by
# VSYNC_ON_ARGS below instead (G6-P59, D-310); the variable stays mapped so session records match play.ps1.
ENV_FROM_PARAM = {
    "R3HD_DISCORD": "DiscordPresence", "R3HD_DS_LIGHT": "DualSenseLight", "R3HD_DS_TRIGGER": "DualSenseTrigger",
    "R3HD_DS_TRIGGER_STRENGTH": "DualSenseTriggerStrength", "R3HD_DS_SPEAKER": "DualSenseSpeaker",
    "R3HD_DS_SPEAKER_VOLUME": "DualSenseSpeakerVolume", "R3HD_REVISIT": "Revisit", "R3HD_LAYER_COORDS": "LayerCoords",
    "R3HD_TEXTURE_ORIENT": "TextureOrient", "R3HD_RED_CORRECTION": "RedCorrection", "R3HD_SKY_CLEAR": "SkyClear",
    "R3HD_LIT_UV_SCROLL": "LitUvScroll", "R3HD_POWER_SWIRL": "PowerSwirl", "R3HD_BEAM_COLOR": "BeamColor", "R3HD_LOCKON_COLOR": "LockonColor", "R3HD_CROWN_CUTOUT": "CrownCutout", "R3HD_ENEMY_OUTFITS": "EnemyOutfits", "R3HD_SEAMLESS_LOOPS": "SeamlessLoops",
    "R3HD_TEXTURE_FILTER": "TextureFilter", "R3HD_EDGE_SMOOTHING": "EdgeSmoothing", "R3HD_SAVING_BOX": "SavingBox", "R3HD_ULTRAWIDE": "Ultrawide", "R3HD_FIELD_OF_VIEW": "FieldOfView", "R3HD_MSAA": "Msaa",
    "R3HD_DISPLAY_VSYNC": "VSync", "R3HD_COMBO_CLOSE": "ComboClose",
    "R3HD_GAMEPLAY_SUBTITLES": "GameplaySubtitles", "R3HD_SUBTITLE_BACKGROUND": "SubtitleBackground", "R3HD_SUBTITLE_SIZE": "SubtitleSize", "R3HD_HUD_TOGGLE": "HudToggle",
    "R3HD_BUTTON_PROMPTS": "ButtonPrompts",
    "R3HD_PAD_LEFT_DEADZONE": "ControllerLeftDeadzone", "R3HD_PAD_RIGHT_DEADZONE": "ControllerRightDeadzone",  # G6-P205
    "R3HD_PAD_CAMERA": "ControllerCameraSensitivity", "R3HD_PAD_INVERT": "ControllerInvertCamera",
    "R3HD_VIBRATION": "ControllerVibration", "R3HD_BRIGHTNESS": "Brightness",  # G6-P263
    "R3HD_UPSCALE": "PictureScaling", "R3HD_SCALE_WHEN_SLOW": "ScaleWhenSlow",  # G6-P272, G6-P273
    "R3HD_SOUND_MONO": "MonoSound", "R3HD_SOUND_BACKGROUND": "BackgroundSound",  # G6-P269
}
GAME_LANGUAGE_ID = {"en": 1, "fr": 4, "es": 5, "it": 6, "de": 3}  # play.ps1 $gameLanguageId
# play.ps1 $testOnly: never inherited from the calling environment into a play session.
TEST_ONLY = ("R3HD_NONINTRUSIVE", "R3HD_TEST_SECONDS", "R3HD_INPUT_SCHEDULE", "R3HD_INPUT_FOLLOW", "R3HD_M5_CAPTURE",
             "R3HD_FRAME_REQUEST", "R3HD_AUDIO_CAPTURE", "R3HD_AUDIO_AFTER", "R3HD_M5_VB_RESIDENCY_CACHE", "R3HD_PLAY",
             "R3HD_TRIAL", "R3HD_FRAME_TRACE", "R3HD_VBLANK_SPIN_US", "R3HD_TEST_WORLD_END", "R3HD_TEST_COMBO_CLOSE",
             "R3HD_TEST_COMBO_PLAYTEST", "R3HD_TEST_COMBO_CAPTURE", "R3HD_TEST_SKY_CLEAR", "R3HD_TEST_CROWN_BLEND", "R3HD_TEST_G6P89_SCALE_3_2", "R3HD_TEST_VK_NO_D24S8", "R3HD_HUD_INPUT_TEST", "R3HD_SAVE_FAULT",
             "R3HD_SAVE_COMMIT", "R3HD_CURSOR", "R3HD_TIMEZONE", "R3HD_M22_DRAW_TRACE", "R3HD_M22_AUDIO",
             "R3HD_AUDIO_AUDIBLE", "R3HD_M24_EVENTS", "R3HD_DIAGNOSTICS", "R3HD_KEYMAP_TEST", "R3HD_PADMAP_TEST",
             "R3HD_PAD_MAP", "R3HD_PADTUNE_TEST", "R3HD_PADTUNE_TEST_DUTY", "R3HD_PAD_LEFT_DEADZONE", "R3HD_PAD_RIGHT_DEADZONE",
             "R3HD_PAD_CAMERA", "R3HD_PAD_INVERT", "R3HD_VIBRATION", "R3HD_BRIGHTNESS", "R3HD_UPSCALE", "R3HD_SCALE_WHEN_SLOW", "R3HD_SOUND_MONO", "R3HD_SOUND_BACKGROUND", "R3HD_DISCORD", "R3HD_DS_LIGHT", "R3HD_DS_TRIGGER", "R3HD_DS_TRIGGER_STRENGTH",
             "R3HD_DS_SPEAKER", "R3HD_DS_SPEAKER_VOLUME", "R3HD_ACH_TEXT", "R3HD_DRAW_SCALE", "R3HD_HUD_MASK", "R3HD_TEST_RESCALE_FAIL", "R3HD_TEST_AWAY", "R3HD_LIVE_TEST", "R3HD_PCSET_TEST", "R3HD_PCSET_HOME",
             "R3HD_PCSET_PYTHON", "R3HD_PCSET_TOOLS", "R3HD_PCSET_SESSION", "R3HD_PCSET_SETTINGS_APP", "R3HD_PCSET_REVISION", "R3HD_BUTTON_PROMPTS", "R3HD_BUTTON_PROMPTS_PLAN", "R3HD_BUTTON_PROMPTS_TEST", "R3HD_BUTTON_PROMPTS_EFFECTIVE",
             "R3HD_EXP_FRAMEGEN_CAPTURE_DIR", "R3HD_EXP_FRAMEGEN_CAPTURE_MIDPOINT", "R3HD_EXP_FRAMEGEN_MODE", "R3HD_FG_SPIN_US",
             "R3HD_EXP_NATIVE_120_CAPTURE_DIR", "R3HD_EXP_NATIVE_120_CAPTURE_START", "R3HD_EXP_NATIVE_120_CAPTURE_COUNT",
             "R3HD_XMA_STREAM_END", "R3HD_MUSIC_SPLICE")
FORBIDDEN_EXTRA = ("--license_mask=", "--user_language=", "--cl=", "--bind_settings=", "--bind_debug_overlay=",
                   "--vulkan_allow_present_mode_")
# G6-P199 / G6-P206 (D-421, D-433): rate and diagnostic variables owned by the launcher (mirroring play.ps1).
# Normal launches set or clear every one of them so stale research variables never leak into a play session.
RATE_ENV_NAMES = ("R3HD_EXP_FRAMEGEN", "R3HD_EXP_FRAMEGEN_OUTPUT_FPS", "R3HD_EXP_NATIVE_FPS", "R3HD_EXP_NATIVE_120",
                  "R3HD_EXP_NATIVE_120_SKEL")
RATE_DIAG_NAMES = ("R3HD_EXP_NATIVE_120_ALPHA", "R3HD_EXP_NATIVE_120_SKEL_PROBE", "R3HD_EXP_NATIVE_RAND_REPLAY",
                   "R3HD_EXP_NATIVE_ZERO_CLOCK", "R3HD_EXP_NATIVE_UNLIMITED_VBLANK_SPIN", "R3HD_EXP_NATIVE_VBLANK_PULLIN",
                   "R3HD_EXP_NATIVE_WRITE_CENSUS", "R3HD_EXP_NATIVE_CENSUS_WRITEWATCH", "R3HD_EXP_NATIVE_CENSUS_WATCH",
                   "R3HD_EXP_NATIVE_CENSUS_DUMP", "R3HD_EXP_FRAMEGEN_HIDDEN_TEST")
# G6-P59 (D-310): V-Sync On for the pinned Vulkan presenter (src/ui/vulkan/vulkan_presenter.cpp, SDK c94f5eb). It
# prefers IMMEDIATE, then MAILBOX, then FIFO_RELAXED, then FIFO; refusing the first three selects FIFO, the only mode
# Vulkan guarantees, which presents once per vertical blank and never tears. With FIFO the presenter reports implicit
# V-Sync, as the D3D12 patch does for Present(1, 0). Off passes nothing: the pinned presentation is unchanged, as on
# Windows. Launch-time cvars only: no SDK patch, no guest vblank change (the SDK's `vsync` cvar is never touched).
VSYNC_ON_ARGS = ("--vulkan_allow_present_mode_immediate=false", "--vulkan_allow_present_mode_mailbox=false",
                 "--vulkan_allow_present_mode_fifo_relaxed=false")
SESSION_LIMIT = 10  # play.ps1 $sessionLimit (M31): an installed home keeps its 10 newest sessions
APP_ID = "rayman3hd-recompiled"  # SDL_APP_ID: the Wayland app_id / X11 WM_CLASS that the desktop entry names


class Refused(Exception):
    pass


def resolve_settings(preset, settings_file, explicit, key_layout, sessions=None):
    cmd = [sys.executable, "-B", str(TOOLS / "r3hd_settings.py"), "resolve"]
    if preset:
        cmd += ["--preset", preset]
    if settings_file:
        cmd += ["--settings", str(settings_file)]
    if explicit:
        cmd += ["--explicit", *explicit]
    if key_layout:
        cmd += ["--key-layout", key_layout]
    if sessions:  # G6-P281 (D-510): basic graphics after two failed starts
        cmd += ["--sessions", str(sessions)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    try:
        out = json.loads(r.stdout)
    except ValueError:
        raise Refused(f"settings resolver failed (exit {r.returncode}): {r.stderr.strip()[-300:]}")
    if r.returncode or out.get("result") != "resolved":
        raise Refused(f"settings refused: {out.get('code')}: {out.get('detail')}")
    return out


def primary_mode(xrandr_text):
    """The primary monitor's mode from `xrandr --current`, as play.ps1 takes the primary display mode (E-377).

    Not the "current W x H" screen size: with several monitors that is their combined desktop (LX2B: 4480x1440 for a
    2560x1440 and a 1920x1080 monitor side by side). The output marked primary wins; else the one at +0+0; else the
    first connected output with a mode. None when no connected output has a mode."""
    outputs = [(bool(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4)), int(m.group(5)))
               for m in re.finditer(r"^\S+ connected (primary )?(\d+)x(\d+)\+(\d+)\+(\d+)", xrandr_text, re.M)]
    if not outputs:
        return None
    pick = next((o for o in outputs if o[0]), None) or next((o for o in outputs if o[3:] == (0, 0)), outputs[0])
    return pick[1], pick[2]


def display_mode():
    """The primary monitor's mode (physical pixels) when xrandr can tell (X11 or XWayland); None otherwise."""
    if not shutil.which("xrandr"):
        return None
    try:
        out = subprocess.run(["xrandr", "--current"], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    return primary_mode(out)


def render_scale(setting, target):
    if setting == "1.5":
        return 1
    if setting != "auto":
        return int(setting)
    import math
    # D-333 Policy A (matching play.ps1 Get-AutoRenderScale): smallest integer N covering the 16:9 picture inside
    # target (min(ceil(W/1280), ceil(H/720)), clamped 1..3). On 1280x800 (16:10 Steam Deck) this selects 1 (720p),
    # not 2 (1440p).
    w, h = target
    if w <= 0 or h <= 0:
        return 1
    scale = min(math.ceil(w / 1280.0), math.ceil(h / 720.0))
    return int(min(3, max(1, scale)))


def wide_columns(scale, target, auto):
    """G6-P232, as play.ps1 Get-WideColumns: the factor for the picture's columns with the ultrawide view."""
    import math
    w, h = target
    if w <= 0 or h <= 0 or w / h < 1.85:
        return scale
    columns = min(4, math.ceil(scale * min(32 / 9, w / h) * 9 / 16 - 0.05))
    if auto:
        columns = min(columns, math.ceil(w / 1280))
    return max(scale, columns)


def mouse_scale(sensitivity):
    return format(round(2 ** ((int(sensitivity) - 50) / 25), 4), "g")


def mods_plan(home, cache, game, enabled):
    root = home / "mods"
    if not enabled:
        return "", "", "", "off (--mods off)", []
    if not (root / "state.json").is_file():
        return "", "", "", "none installed", []
    cmd = [sys.executable, "-B", str(TOOLS / "r3hd_mods.py"), "plan", "--json", "--mods-root", str(root),
           "--cache", str(cache / "mods"), "--game-dir", str(game), "--home", str(home)]
    try:
        out = json.loads(subprocess.run(cmd, capture_output=True, text=True).stdout)
    except ValueError:
        out = None
    if not out or out.get("result") != "ok":
        detail = f"{out.get('code')}: {out.get('detail')}" if out else "no result"
        return "", "", "", "none applied", [f"the mod list could not be used ({detail}); the game's own data is used"]
    notes = [f"{m['id']} is not applied: {m.get('code')} {m.get('detail')}" for m in out.get("mods", [])
             if m.get("enabled") and m.get("state") != "active"]
    active = out.get("active") or []
    plan = out.get("plan", "") if active else ""
    ach = out.get("achievement_text", "") if active else ""
    tex_replace = out.get("texture_replace", "") if active else ""
    hires_count = int(out.get("hires_textures") or 0)
    if active:
        hires_part = f", {hires_count} hires textures" if hires_count else ""
        text = f"{', '.join(active)} ({out.get('ranges')} ranges{hires_part})"
    else:
        text = "none enabled"
    return plan, ach, tex_replace, text, notes


def linux_frame_rate_env(resolved, v, notes):
    """G6-P209 (D-436): map the resolved frame rate plan onto Linux Vulkan runtime variables.

    Native High-FPS (61..360 FPS and Unlimited) and optional Vulkan image-based Frame Generation
    (60 -> 120 and hybrid 2x up to 360 FPS) are supported natively on Linux.
    """
    rate_plan = resolved.get("frame_rate") or {}
    rate_mode = str(rate_plan.get("mode") or "original60")
    rate_env = {name: "" for name in (*RATE_DIAG_NAMES, *RATE_ENV_NAMES)}
    src_env = rate_plan.get("env") or {}
    if rate_mode in ("fg", "fg_legacy120", "native", "native_unlimited"):
        for name in RATE_ENV_NAMES:
            if src_env.get(name):
                rate_env[name] = str(src_env[name])
    return rate_mode, rate_env


def sessions_to_prune(root, keep):
    """play.ps1 Get-SessionsToPrune: session folders (timestamp names only) beyond the keep newest; nothing else."""
    if not root.is_dir():
        return []
    names = sorted(p.name for p in root.iterdir() if p.is_dir() and not p.is_symlink()
                   and re.fullmatch(r"\d{8}-\d{6}", p.name))
    return names[:len(names) - keep] if len(names) > keep else []


def build_plan(a, now=None):
    home = Path(a.home).expanduser().resolve()
    bin_dir = Path(a.bin).expanduser().resolve() if a.bin else home / "bin"
    game = Path(a.game).expanduser().resolve() if a.game else home / "data" / "content"
    installed = (home / "installer.json").is_file()  # play.ps1 $installed
    exe = bin_dir / "r3hd"
    for extra in a.extra:
        if not re.match(r"^--[a-z0-9_]+=", extra):
            raise Refused(f"extra arguments look like --name=value: {extra}")
        if extra.startswith(FORBIDDEN_EXTRA):
            raise Refused(f"{extra.split('=')[0]} is chosen by a launcher option or setting, not through --extra")
    settings_file = Path(a.settings).expanduser() if a.settings else None
    if not settings_file and not a.preset and (home / "settings.json").is_file():
        settings_file = home / "settings.json"
    own = settings_file is not None and settings_file == home / "settings.json"
    resolved = resolve_settings(a.preset, settings_file, a.set, a.key_layout, home / "sessions" if own else None)
    v = {param: str(resolved["values"][key]) for param, key in SETTING_PARAMS.items()}

    problems = []
    if not a.dry_run or a.check:
        if not os.access(exe, os.X_OK):
            problems.append(f"executable missing: {exe}")
        xex = game / "Default.xex"
        if not xex.is_file():
            problems.append(f"extracted game content missing: {xex}")
        elif hashlib.sha256(xex.read_bytes()).hexdigest() != XEX_SHA256:
            problems.append("Default.xex does not match the hash this build was translated from")
    if problems:
        raise Refused("; ".join(problems))

    stamp = (now or datetime.datetime.now()).strftime("%Y%m%d-%H%M%S")
    session = home / "sessions" / stamp
    user = home / "profiles" / a.profile / "user"
    cache = home / "cache"
    fullscreen = v["Display"] == "fullscreen"
    args = [f"--game_data_root={game}", f"--user_data_root={user}", f"--cache_root={cache}", "--gpu_plugin=xenos",
            f"--log_level={a.log_level}", "--log_flush_interval=1", f"--log_file={session / 'runtime.log'}",
            f"--mnk_mode={'false' if a.no_keyboard else 'true'}", f"--fullscreen={'true' if fullscreen else 'false'}"]
    if v["MouseCamera"] == "on":
        args += ["--mnk_mouse=true", f"--mnk_sensitivity={mouse_scale(v['MouseSensitivity'])}"]
    if v["MouseButtons"] == "on":
        args.append("--mnk_mouse_buttons=true")
    if not a.dev_overlay:
        args += ["--bind_settings=None", "--bind_debug_overlay=None"]
    if v["Diagnostics"] == "standard":
        args.append("--log_max_files=2")
    notes = []
    target, target_source = (1280, 720), "default window"
    if fullscreen:
        mode = display_mode()
        if mode:
            target, target_source = mode, "primary display mode (xrandr)"
        else:
            target_source = "display mode unavailable, assumed 1280x720"
    elif v["WindowSize"] != "auto":
        w, h = (int(x) for x in v["WindowSize"].split("x"))
        args += [f"--window_width={w}", f"--window_height={h}"]
        target, target_source = (w, h), "window"
        notes.append("window size is passed as is (no work-area fitting or display scaling on Linux)")
    scale_3_2 = v["RenderScale"] == "1.5"
    scale = 1 if scale_3_2 else render_scale(v["RenderScale"], target)
    scale_record = 1.5 if scale_3_2 else scale
    columns = wide_columns(scale, target, v["RenderScale"] == "auto") if v["Ultrawide"] == "on" and not scale_3_2 else scale
    render_w = 1920 if scale_3_2 else 1280 * columns
    render_h = 1080 if scale_3_2 else 720 * scale
    args.append(f"--resolution_scale={scale}")
    if columns != scale:
        args.append(f"--draw_resolution_scale_x={columns}")
    keyboard = resolved.get("keyboard") or {}
    controller = resolved.get("controller") or {}
    if not a.no_keyboard:
        named = {e.split("=", 1)[0] for e in a.extra if e.startswith("--keybind_")}
        key_args = [k for k in keyboard.get("args", []) if k.split("=", 1)[0] not in named]
        if any(re.match(r"^--keybind_[a-z_]+=.*\+", e) for e in a.extra) or any(e.startswith("--mnk_modifier_keys=") for e in a.extra):
            key_args = [k for k in key_args if not k.startswith("--mnk_modifier_keys=")]
        args += key_args
    args.append(f"--user_language={GAME_LANGUAGE_ID[v['GameLanguage']]}")
    if platform.machine() in ("aarch64", "arm64"):
        # drivers of small chips often have neither; the runtime then prepares points and rectangles itself, same picture (E-828)
        args += ["--vulkan_require_geometry_shader=false", "--vulkan_require_fill_mode_non_solid=false"]
    vsync_on = v["VSync"] == "on"
    if vsync_on:
        args += VSYNC_ON_ARGS
    args += a.extra

    plan, ach_text, tex_replace, mods_text, mod_notes = mods_plan(home, cache, game, a.mods == "on")
    notes += mod_notes
    rate_mode, rate_env = linux_frame_rate_env(resolved, v, notes)
    if vsync_on and rate_mode == "fg" and rate_env.get("R3HD_EXP_FRAMEGEN") == "hybrid":
        args = [x for x in args if x not in VSYNC_ON_ARGS]
        notes.append("Hybrid Frame Generation disables Vulkan FIFO V-Sync for accurate pacing")
    env = {k: v[p] for k, p in ENV_FROM_PARAM.items()}
    env.update(rate_env)
    env["R3HD_RENDER_SCALE_3_2"] = "1" if scale_3_2 else ""
    env.update({
        "R3HD_PLAY": "1",
        "R3HD_PAD_MAP": str(controller.get("env") or ""),
        "R3HD_PCSET_SESSION": ";".join(f"{SETTING_PARAMS[p]}={v[p]}" for p in SETTING_PARAMS),
        "R3HD_VBLANK": "deadline" if v["Pacing"] == "precise" else "poll",
        "R3HD_WATER_LAYERS": "",
        "R3HD_MODS_PLAN": plan,
        "R3HD_TEXTURE_REPLACE": tex_replace,
        "R3HD_TEXTURE_REPLACE_LOG": "1" if v["Diagnostics"] == "detailed" else "",
    })
    if ach_text:
        env["R3HD_ACH_TEXT"] = ach_text
    if v["Cursor"] == "visible":
        env["R3HD_CURSOR"] = "visible"
    if v["SaveClock"] == "utc":
        env["R3HD_TIMEZONE"] = "utc"
    if v["Diagnostics"] == "detailed":
        env["R3HD_DIAGNOSTICS"] = "detailed"
    if a.license == "trial":
        env["R3HD_TRIAL"] = "1"
    # D-139 (play.ps1): F4 saves through the engine of this home only when the launch uses the home's own
    # settings.json (no --preset / other --settings); otherwise it is session-only. No Settings app on Linux yet.
    home_settings = home / "settings.json"
    pcset_home = installed and settings_file is not None and settings_file.resolve() == home_settings.resolve()
    if pcset_home:
        env.update({"R3HD_PCSET_HOME": str(home), "R3HD_PCSET_PYTHON": sys.executable, "R3HD_PCSET_TOOLS": str(TOOLS),
                    # G6-P227 acceptance 3 (E-728): the settings.json this launch started from (the engine's revision)
                    "R3HD_PCSET_REVISION": hashlib.sha256((home / "settings.json").read_bytes()).hexdigest()})
    pcset_text = f"F4; saves to {home}" if pcset_home else "F4; this session only (no installation settings)"
    env["SDL_APP_ID"] = APP_ID
    prune = sessions_to_prune(home / "sessions", SESSION_LIMIT - 1) if installed else []
    notes.append("the Windows save keeper (play_savekeeper.ps1 save history) is not part of the Linux launcher")
    return {
        "executable": str(exe), "session": str(session), "arguments": args, "env": env,
        "installed": installed, "pc_settings": pcset_text, "prune_sessions": prune,
        "settings": {"label": resolved.get("label"), "file": str(settings_file) if settings_file else "",
                     "values": resolved["values"], "warnings": resolved.get("warnings", [])},
        "safe_graphics": resolved.get("safe_graphics"),
        "render_scale": scale_record,
        "render_scale_option": v["RenderScale"],
        "render": f"{render_w}x{render_h} internal (scale {scale_record}), target {target[0]}x{target[1]} ({target_source})",
        "keyboard": f"{keyboard.get('layout_name')} ({keyboard.get('state')})" if not a.no_keyboard else "none",
        "controller": f"{controller.get('state')}{': ' + controller['env'] if controller.get('env') else ''}",
        "mods": mods_text, "notes": notes,
        "frame_rate_mode": rate_mode,
        "frame_rate_limit": v["FrameRateLimit"],
        "vsync": "on (Vulkan FIFO presentation)" if vsync_on else "off (presentation unchanged)",
    }


SETTINGS_ID = APP_ID + "-settings"
FALLBACK_ICONS = {APP_ID: "app/icons/rayman3hd-recompiled.png", SETTINGS_ID: "app/icons/rayman3hd-recompiled-settings.png"}


def png_size(png):
    """(width, height) of a PNG, or None."""
    if png[:8] != b"\x89PNG\r\n\x1a\n" or png[12:16] != b"IHDR" or len(png) < 24:
        return None
    return int.from_bytes(png[16:20], "big"), int.from_bytes(png[20:24], "big")


def ico_png(data):
    """The PNG of a one-image ICO with a PNG entry (r3hd_installer.play_icon_bytes), or None."""
    if len(data) > 22 and data[:4] == b"\0\0\1\0":
        size, offset = int.from_bytes(data[14:18], "little"), int.from_bytes(data[18:22], "little")
        png = data[offset:offset + size]
        if png_size(png):
            return png
    return None


def game_icon(home, package=None):
    """E-379: the game's own icon, as Windows uses it: data/play_icon.ico, written by the engine from the person's
    package (r3hd_installer.write_play_icon; game-derived, local, never shipped). With `package` (the person's own
    package file) it is made from that package's header, after the engine checks that it is the package the data
    came from. Returns (png, "package") or (None, reason)."""
    ico = home / "data" / "play_icon.ico"
    if package is not None:
        sys.path.insert(0, str(TOOLS))
        import r3hd_installer as engine
        try:  # the package the data came from, else the supported release's own package identity
            content_id = engine.read_json(home / "data" / "intake.json").get("source", {}).get("content_id")
        except (OSError, ValueError, AttributeError):
            content_id = None
        content_id = content_id or engine.load_releases()[0]["package"]["content_id"]
        data = engine.play_icon_bytes(Path(package), content_id)
        if data is None:
            return None, "the package has no usable thumbnail or is not the package the data came from"
        if not ico.is_file() or ico.read_bytes() != data:
            ico.write_bytes(data)
    if ico.is_file():
        png = ico_png(ico.read_bytes())
        if png:
            return png, "package"
    return None, "no data/play_icon.ico (game data supplied as an extracted folder)"


def desktop_escape(value):
    """A quoted Exec argument (freedesktop Desktop Entry spec: \\ " ` $ escaped inside double quotes)."""
    return '"' + re.sub(r'([\\"`$])', r"\\\1", str(value)) + '"'


def refresh_desktop_cache(base, run=subprocess.run):
    """Best effort: let the menu notice a new or removed entry at once (absent tools are skipped)."""
    for argv in (["update-desktop-database", str(base / "applications")], ["kbuildsycoca6"], ["kbuildsycoca5"]):
        if shutil.which(argv[0]):
            try:
                run(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60, check=False)
            except (OSError, subprocess.SubprocessError):
                pass
            if argv[0].startswith("kbuildsycoca"):
                break


def desktop_entry(home, data_home=None, package=None, refresh=True):
    """Per-user desktop entries (freedesktop) for this home: the game (Play.sh) and Settings (Settings.sh), with the
    icons Windows uses: the game's own thumbnail from the person's package when it is available (see game_icon),
    else the application's neutral fallback icon (the same Fluent artwork as r3hd.exe's icon resource, shipped in
    app/icons). The game entry's file name and StartupWMClass equal SDL_APP_ID, the Wayland app_id / X11 WM_CLASS
    the launcher gives the window, so KDE matches the window and taskbar button to it. Icon= names the installed
    file by absolute path (no icon-theme cache to refresh). Returns {"written": [...], "icon": source}."""
    home = Path(home).expanduser().resolve()
    base = Path(data_home or os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share").expanduser()
    png, why = game_icon(home, package)
    source = "package"
    if png is None:
        fallback = home / FALLBACK_ICONS[APP_ID]
        png, source = (fallback.read_bytes(), "fallback") if fallback.is_file() else (None, "none")
    written, removed = [], remove_icons(base)
    entries = {APP_ID: ("Rayman 3 HD Recompiled", "Play (experimental Linux build; uses your own game data)",
                        "Play.sh", png, "Game;"),
               SETTINGS_ID: ("Rayman 3 HD Recompiled Settings", "Preset, display, controls and other settings",
                             "Settings.sh", (home / FALLBACK_ICONS[SETTINGS_ID]).read_bytes()
                             if (home / FALLBACK_ICONS[SETTINGS_ID]).is_file() else None, "Game;Settings;")}
    for app_id, (name, comment, script, icon_png, categories) in entries.items():
        icon_line = ""
        size = png_size(icon_png or b"")
        if size:
            icon = base / f"icons/hicolor/{size[0]}x{size[1]}/apps" / f"{app_id}.png"
            icon.parent.mkdir(parents=True, exist_ok=True)
            icon.write_bytes(icon_png)
            written.append(str(icon))
            icon_line = f"Icon={icon}\n"
        entry = base / "applications" / f"{app_id}.desktop"
        entry.parent.mkdir(parents=True, exist_ok=True)
        entry.write_text("[Desktop Entry]\nType=Application\nVersion=1.5\n"
                         f"Name={name}\nComment={comment}\nExec={desktop_escape(home / script)}\nPath={home}\n"
                         f"{icon_line}Terminal=false\nCategories={categories}\nStartupNotify=true\n"
                         f"StartupWMClass={app_id}\nX-R3HD-Home={home}\n", encoding="utf-8")
        written.append(str(entry))
    if refresh:
        refresh_desktop_cache(base)
    return {"written": written, "icon": source, "icon_note": None if source == "package" else why,
            "replaced_icons": [str(r) for r in removed if str(r) not in written]}


def remove_icons(base):
    """Our installed icons in every size (an icon of another size must not shadow the new one)."""
    removed = []
    for app_id in (APP_ID, SETTINGS_ID):
        for icon in sorted((base / "icons/hicolor").glob(f"*/apps/{app_id}.png")):
            icon.unlink()
            removed.append(icon)
    return removed


def entry_home(entry):
    m = re.search(r"^X-R3HD-Home=(.*)$", entry.read_text(encoding="utf-8", errors="replace"), re.M) \
        if entry.is_file() else None
    return m.group(1) if m else None


def remove_desktop_entry(home, data_home=None, refresh=True):
    """Remove the entries and icons desktop_entry wrote for THIS home (an entry of another home is kept)."""
    home = Path(home).expanduser().resolve()
    base = Path(data_home or os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share").expanduser()
    entries = [base / "applications" / f"{i}.desktop" for i in (APP_ID, SETTINGS_ID)]
    if any(entry_home(e) not in (None, str(home)) for e in entries):
        return {"removed": [], "kept": "the entries belong to another home: " + str(entry_home(entries[0]))}
    removed = [str(e) for e in entries if e.is_file()]
    for e in entries:
        if e.is_file():
            e.unlink()
    removed += [str(i) for i in remove_icons(base)]
    if refresh:
        refresh_desktop_cache(base)
    return {"removed": removed}


def update_desktop_entry_if_present(home, data_home=None):
    """Keep an existing entry of this home current (icon, paths) at each start; never creates one."""
    base = Path(data_home or os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share").expanduser()
    if entry_home(base / "applications" / f"{APP_ID}.desktop") == str(Path(home).expanduser().resolve()):
        try:
            return desktop_entry(home, data_home)
        except OSError:
            return None
    return None


def prepare_button_prompt_plan(plan, run=None):
    """Generate local artwork only for a real launch; failures retain Xbox artwork. D-500: also with Xbox prompts, so that PC Settings can change
    to PlayStation while the game runs; it is drawn once and then kept."""
    plan["env"]["R3HD_BUTTON_PROMPTS_PLAN"] = ""
    run = run or subprocess.run
    try:
        paths = dict(arg[2:].split("=", 1) for arg in plan["arguments"] if "=" in arg)
        argv = [sys.executable, str(TOOLS / "r3hd_button_prompts.py"), "--game-dir", paths["game_data_root"],
                "--cache", str(Path(paths["cache_root"]) / "button_prompts")]
        if plan["env"].get("R3HD_MODS_PLAN"):
            argv += ["--mods-plan", plan["env"]["R3HD_MODS_PLAN"]]
        result = run(argv, capture_output=True, text=True, check=False)
        data = json.loads(result.stdout)
        if not isinstance(data, dict):
            raise ValueError("invalid artwork result")
        if result.returncode == 0 and data.get("result") == "ok" and data.get("plan"):
            plan["env"]["R3HD_BUTTON_PROMPTS_PLAN"] = data["plan"]
            return
        reason = data.get("reason", "artwork plan unavailable")
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        reason = "artwork plan unavailable"
    if plan["env"].get("R3HD_BUTTON_PROMPTS", "auto") == "xbox":
        return   # nothing was asked for that is missing now
    note = f"Button prompts: existing artwork retained ({reason})."
    plan.setdefault("notes", []).append(note)
    print(note, file=sys.stderr)


def launch(plan, bin_dir):
    prepare_button_prompt_plan(plan)
    session = Path(plan["session"])
    for name in plan.get("prune_sessions", []):  # M31: only timestamp-named session folders of an installed home
        shutil.rmtree(session.parent / name, ignore_errors=True)
    session.mkdir(parents=True, exist_ok=True)
    plan["platform"] = "linux"  # G6-P58: the support report applies the Linux rules even to an unfinished record
    (session / "session.json").write_text(json.dumps(plan, indent=1) + "\n", encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if k not in TEST_ONLY}
    for k, v in plan["env"].items():
        if v:
            env[k] = v
        else:
            env.pop(k, None)  # empty: the variable stays unset, as in play.ps1
    env["LD_LIBRARY_PATH"] = os.pathsep.join(p for p in (str(bin_dir), os.environ.get("LD_LIBRARY_PATH", "")) if p)
    keeper = save_keeper(plan)
    plan["started"] = datetime.datetime.now().isoformat()  # G6-P58: for the duration in the finished session.json
    try:
        game = subprocess.Popen([plan["executable"], *plan["arguments"]], env=env, cwd=session)  # play.ps1: -WorkingDirectory $session
    except OSError:
        if keeper:
            keeper.drop_unstarted()
        raise
    while True:
        try:
            code = game.wait(None if keeper is None else 2)
            break
        except subprocess.TimeoutExpired:
            keep_saves(keeper, "changed during the session")
        except KeyboardInterrupt:   # Ctrl+C reaches the game too; its end is still awaited
            continue
    keep_saves(keeper, "after the session", final=True)
    if keeper and keeper.index:
        plan["save_snapshots"], plan["save_history"] = keeper.index, str(keeper.history)
    return code


def save_keeper(plan):
    """G6-P270 (D-497): play.ps1's save keeper. A copy before the game, one after each change; a fault in it never stops the game."""
    try:
        sys.path.insert(0, str(TOOLS))
        import r3hd_saves
        user = next(x.split("=", 1)[1] for x in plan["arguments"] if x.startswith("--user_data_root="))
        session = Path(plan["session"])
        keeper = r3hd_saves.Keeper(user, session.parent.parent / "save_history" / session.name)
        keeper.look("before the session", final=True)
        return keeper
    except (ImportError, OSError, ValueError, StopIteration) as e:
        print(f"note: earlier saves are not kept this time: {type(e).__name__}", file=sys.stderr)
        return None


def keep_saves(keeper, reason, final=False):
    try:
        if keeper:
            keeper.look(reason, final)
    except (OSError, ValueError):
        keeper.pending = None   # the game was writing: the next look tries again


def log_census(session):
    """play.ps1 Get-LogCensus over runtime.N.log (oldest first) and runtime.log: counts, GPU/swapchain info,
    bounded error lines, and the last 15 lines. Windows-only parts (m2_faults.log, licence masks) are left out."""
    census = {"lines": 0, "warning": 0, "error": 0, "critical": 0, "stub_imports": 0, "last_lines": [],
              "error_lines": [], "gpu_adapter": None, "gpu_driver": None, "swapchain": None, "last_stage": None}
    draw_scale = None
    err_first, err_last = [], []
    rotated = sorted(session.glob("runtime.*.log"), key=lambda p: int(p.name.split(".")[1])
                     if p.name.split(".")[1].isdigit() else -1, reverse=True)
    for f in [*rotated, session / "runtime.log"]:
        if not f.is_file():
            continue
        with open(f, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                line = line.rstrip("\r\n")
                census["lines"] += 1
                for level in ("warning", "error", "critical"):
                    if f"] [{level}] " in line:
                        census[level] += 1
                        if level in ("error", "critical"):
                            if len(err_first) < 4:
                                err_first.append(line)
                            else:
                                err_last = (err_last + [line])[-4:]
                        break
                if " stub=true count=1 " in line:
                    census["stub_imports"] += 1
                if "R3HD_GPU vulkan_selected " in line:
                    m = re.search(r'name="([^"]+)"', line)
                    if m:
                        census["gpu_adapter"] = m.group(1)
                    dm = re.search(r'driver=(0x[0-9A-Fa-f]+)\s+api=([0-9.]+)', line)
                    if dm:
                        census["gpu_driver"] = f"vulkan {dm.group(2)} driver={dm.group(1)}"
                elif "VulkanPresenter: Created " in line:
                    census["swapchain"] = line.split("VulkanPresenter: ", 1)[1].strip()
                if "M15 draw_scale " in line:
                    dsm = re.search(r"\bM15 draw_scale x=(\d{1,2}) y=(\d{1,2}) as_requested=(true|false)\b", line)
                    if dsm:
                        draw_scale = {"x": int(dsm.group(1)), "y": int(dsm.group(2)), "den": 1,
                                      "as_requested": dsm.group(3) == "true"}
                if "G6P89 active=1" in line:
                    draw_scale = {"x": 3, "y": 3, "den": 2, "as_requested": True}
                elif "G6P89 active=0 requested=1" in line:
                    if draw_scale is not None:
                        draw_scale["as_requested"] = False
                    else:
                        draw_scale = {"x": 1, "y": 1, "den": 1, "as_requested": False}
                census["last_lines"] = (census["last_lines"] + [line])[-15:]
    if draw_scale is not None:
        census["draw_scale"] = draw_scale
    census["error_lines"] = err_first + err_last
    return census


def finalize_session(plan, exit_code, ended=None):
    """G6-P58: complete session.json after the game ends, with the fields play.ps1 records that apply on Linux, so the
    shared support report (r3hd_installer.py support-report) can read it. A negative exit code is a signal
    (subprocess). Nothing is guessed: no NTSTATUS code, no Windows crash handler fields."""
    session = Path(plan["session"])
    ended = ended or datetime.datetime.now()
    record = dict(plan)
    values = plan.get("settings", {}).get("values", {})
    scale_3_2 = plan.get("env", {}).get("R3HD_RENDER_SCALE_3_2") == "1"
    scale = next((a.split("=", 1)[1] for a in plan.get("arguments", []) if a.startswith("--resolution_scale=")), None)
    scale_record = 1.5 if scale_3_2 else (int(scale) if scale and scale.isdigit() else scale)
    record.update({
        "platform": "linux", "preset": plan.get("settings", {}).get("label"),
        "license_mode": "trial" if plan.get("env", {}).get("R3HD_TRIAL") else "full",
        "render_scale": scale_record,
        "render_scale_option": values.get("render_scale"),
        **{k: values[k] for k in ("display", "pacing", "display_vsync", "frame_rate_limit", "frame_gen",
                                  "diagnostics", "game_language", "controller_prompts",
                                  "controller_camera_sensitivity", "controller_invert_camera",
                                  "controller_left_deadzone", "controller_right_deadzone", "controller_vibration", "brightness", "picture_scaling", "scale_when_slow", "mono_sound", "background_sound") if k in values},
        "ended": ended.isoformat(), "exit_code": exit_code, "clean_exit": exit_code == 0,
        "crash_report": (session / "r3hd_crash.txt").is_file(), "log": log_census(session),
    })
    if plan.get("started"):
        record["seconds"] = round((ended - datetime.datetime.fromisoformat(plan["started"])).total_seconds(), 1)
    if exit_code < 0:
        try:
            record["exit_signal"] = signal.Signals(-exit_code).name
        except ValueError:
            record["exit_signal"] = f"signal {-exit_code}"
    try:
        h = hashlib.sha256()
        with open(plan["executable"], "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
        record["executable_sha256"] = h.hexdigest()
    except OSError:
        pass
    (session / "session.json").write_text(json.dumps(record, indent=1) + "\n", encoding="utf-8")
    return record


def write_support_report(session, run=subprocess.run):
    """G6-P46/G6-P58: the redacted local support_report.txt, through the same engine command play.ps1 calls.
    Best effort: returns its path or None; never raises, never changes the session's exit code. Nothing is uploaded."""
    session = Path(session)
    try:
        r = run([sys.executable, "-B", str(TOOLS / "r3hd_installer.py"), "support-report", "--home",
                 str(session.parent.parent), "--session", session.name, "--json"],
                capture_output=True, text=True, timeout=120, check=False)
        return json.loads(r.stdout)["report"] if r.returncode == 0 else None
    except Exception:  # noqa: BLE001 - any failure leaves the session result untouched
        return None


def finish(plan, exit_code, run=subprocess.run):
    """Record the session and write the support report, best effort; returns exit_code unchanged."""
    try:
        record = finalize_session(plan, exit_code)
        sig = f" ({record['exit_signal']})" if record.get("exit_signal") else ""
        print(f"Session {Path(plan['session']).name} ended after {record.get('seconds', '?')} s, exit code {exit_code}{sig}.")
    except Exception as e:  # noqa: BLE001
        print(f"note: session.json could not be completed: {type(e).__name__}", file=sys.stderr)
    print(f"Diagnostics: {plan['session']}")
    report = write_support_report(plan["session"], run)
    if report:
        print(f"Support report (redacted; review before sharing): {report}")
    return exit_code


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--bin", help="directory with r3hd, librexruntime.so and the GPU plugin (default: HOME/bin)")
    ap.add_argument("--game", help="the extracted game content, holding Default.xex (default: HOME/data/content)")
    ap.add_argument("--home", default=os.path.join(os.environ.get("XDG_DATA_HOME", "~/.local/share"), "r3hd"),
                    help="profiles, cache, sessions, mods and settings.json (default: $XDG_DATA_HOME/r3hd)")
    ap.add_argument("--profile", default="default")
    ap.add_argument("--preset", choices=("vanilla", "hdplus", "custom"))
    ap.add_argument("--settings", help="a settings.json (default: HOME/settings.json when it exists and no --preset)")
    ap.add_argument("--set", action="append", default=[], metavar="KEY=VALUE", help="an explicit setting (wins)")
    ap.add_argument("--key-layout")
    ap.add_argument("--mods", choices=("on", "off"), default="on")
    ap.add_argument("--license", choices=("full", "trial"), default="full")
    ap.add_argument("--no-keyboard", action="store_true")
    ap.add_argument("--dev-overlay", action="store_true")
    ap.add_argument("--log-level", choices=("info", "debug", "warn"), default="info")
    ap.add_argument("--extra", action="append", default=[], help="an extra runtime argument --name=value")
    ap.add_argument("--dry-run", action="store_true", help="print the plan as JSON and start nothing")
    ap.add_argument("--check", action="store_true", help="with --dry-run: also run the preflight checks")
    ap.add_argument("--desktop-entry", action="store_true",
                    help="write the per-user desktop entries (game, Settings) and icons for HOME, then exit")
    ap.add_argument("--remove-desktop-entry", action="store_true",
                    help="remove the desktop entries and icons this home wrote, then exit")
    ap.add_argument("--package", help="with --desktop-entry: your own package file, for the game's icon")
    a = ap.parse_args(argv)
    if a.desktop_entry or a.remove_desktop_entry:
        r = remove_desktop_entry(a.home) if a.remove_desktop_entry else desktop_entry(a.home, package=a.package)
        print("R3HD_PLAY_DESKTOP " + json.dumps(r, sort_keys=True))
        return 0
    try:
        plan = build_plan(a)
    except Refused as e:
        print(f"R3HD_PLAY REFUSED: {e}", file=sys.stderr)
        return 2
    if a.dry_run:
        print(json.dumps(plan, indent=1))
        return 0
    for w in plan["settings"]["warnings"] + plan["notes"]:
        print(f"note: {w}")
    print(f"R3HD_PLAY session={plan['session']} preset={plan['settings']['label']} render={plan['render']} mods={plan['mods']}")
    print(f"In-game PC Settings: {plan['pc_settings']}")
    print(f"V-Sync: {plan['vsync']}")
    if plan.get("installed"):
        update_desktop_entry_if_present(a.home)  # E-379: an existing entry follows this home (icon, paths)
    return finish(plan, launch(plan, Path(plan["executable"]).parent))


if __name__ == "__main__":
    sys.exit(main())
