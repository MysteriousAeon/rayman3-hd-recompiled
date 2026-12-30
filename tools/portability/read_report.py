#!/usr/bin/env python3
"""Reads the one report file of a device test (Switch R3HD_REPORT.txt, the Android report, support_report.txt of Windows and Linux,
a runtime log) and says what worked.

    read_report.py REPORT.txt|REPORT.zip        exit code 0: nothing failed

Every line is PASS, FAIL or ----  (not tried in that session, which is no pass)."""
import collections
import functools
import operator
import re
import sys
import zipfile
from pathlib import Path


def text_of(path: Path) -> str:
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as z:
            return "\n".join(z.read(n).decode("utf-8", "replace") for n in z.namelist() if n.endswith((".txt", ".log")))
    return path.read_text("utf-8", "replace")


def numbers(pattern: str, text: str) -> list[float]:
    return [float(v) for v in re.findall(pattern, text)]


def middle(values: list[float]) -> float:
    return sorted(values)[len(values) // 2] if values else 0.0


def read(text: str) -> list[tuple[str, str, str]]:
    """(PASS | FAIL | ----, what, detail)"""
    rows = []

    def row(tried: bool, ok: bool, what: str, detail: str = "") -> None:
        rows.append((("PASS" if ok else "FAIL") if tried else "----", what, detail.strip()))

    first = re.search(r"first check: (system .*)", text)
    stopped = re.search(r"first check: stopped\n(.*(?:\n.+)?)", text)
    console = bool(first or stopped or "R3HD_SWITCH_MEMORY" in text)
    if console:
        row(bool(first or stopped), not stopped, "first check of the console", stopped[1] if stopped else first[1] if first else "")
    phone = re.search(r"^device (.*)", text, re.M)
    if phone:
        rows.append(("----", "device", phone[1]))
    card = re.search(r'R3HD_GPU vulkan_selected name="([^"]+)".*?driver=(\S+)', text)
    if not card:                                              # Windows with Direct3D 12: the adapter that the game's own choice names
        chosen = re.search(r"R3HD_GPU select .*?found=1", text) and re.search(r'R3HD_GPU adapter .*?name="([^"]+)".*?software=0 (d3d12)', text)
        card = chosen
    refused = re.search(r"(Failed to create a Vulkan logical device.*|Couldn't choose a compatible Vulkan.*|Unable to create graphics provider)", text)
    row(bool(card or refused), bool(card) and not refused, "graphics driver", refused[1] if refused else f"{card[1]}, " + ("Direct3D 12" if card[2] == "d3d12" else f"driver {card[2]}") if card else "")
    chain = re.search(r"Created (\d+x\d+) swapchain", text) or re.search(r"host_swapchain_create size=(\d+x\d+)", text)
    row(bool(card), bool(chain), "a picture surface", chain[1] if chain else "none was made")
    made = re.search(r"R3HD first_pipelines made=(\d+) of=(\d+) seconds=([\d.]+)", text)
    if made:
        row(False, True, "shaders before the first picture", f"{made[1]} of {made[2]} in {made[3]} seconds")
    levels = list(dict.fromkeys(re.findall(r"R3HD mouse context gameplay=1 level=(\w+)", text)
                              or [a for a, b in re.findall(r"vfs_open path=D:.GamedataBIN.(\w+).(\w+)\.lvl result=00000000", text, re.I)
                                  if a == b and a.lower() not in ("menu_00", "menu_10", "menumap")]))         # opened files, where no mouse line says it
    swaps = [int(v) for v in re.findall(r"import=__imp__VdSwap stub=false count=(\d+)", text)]
    loads = [(int(p), int(s)) for p, s in re.findall(r"R3HD load pictures=(\d+).*?seconds=(\d+)", text)]
    row(bool(chain), bool(loads) or (bool(swaps) and max(swaps) > 100), "the game made pictures",
        f"{max(swaps)} from the game" if swaps else f"{sum(p for p, _ in loads)}" if loads else "none")
    row(bool(chain), bool(levels), "play in a level", ", ".join(levels[:8]) or "no level was reached")
    each, gpu = numbers(r"R3HD load .*?each_ms=([\d.]+)", text), numbers(r"R3HD load .*?gpu_ms=([\d.]+)", text)
    row(bool(each), any(gpu), "the graphics chip drew them", f"{middle(gpu):.1f} ms each in the middle" if any(gpu) else "it measured no work: nothing was drawn, or its clock gives nothing (as in an emulator)")
    wanted = middle(numbers(r"R3HD load .*?wanted_ms=([\d.]+)", text))
    row(bool(each), bool(each) and middle(each) <= wanted * 1.1, "speed", f"{1000 / max(middle(each), .01):.0f} pictures a second in the middle of the "
        f"session, slowest part {1000 / max(max(each, default=1), .01):.0f}; graphics chip {middle(gpu):.1f} ms of {wanted:.1f}" if each else "")
    fps = [v for v in numbers(r"\| juego ([\d.]+) fps", text) if v > 0]
    if fps:
        rows.append(("----", "speed on the console", f"{middle(fps):.0f} a second in the middle, {min(fps):.0f} to {max(fps):.0f}"))
    parts = [dict((k, int(v)) for k, v in re.findall(r"(\w+)_mb=(-?\d+)", line)) for line in re.findall(r"R3HD_SWITCH_MEMORY (.*)", text)]
    changes = list(re.finditer(r"R3HD rescale frame=\d+ from=(\d+)x(\d+) to=(\d+)x(\d+) halves .*?retreat=(\d) .*?total_ms=([\d.]+)", text))
    lost = "caches could not be made" in text or any(c[5] == "1" for c in changes)
    after = bool(changes) and bool(re.search(r"R3HD load |import=__imp__VdSwap", text[changes[-1].end():]))
    down, up = (any((int(c[3]) * int(c[4]) - int(c[1]) * int(c[2])) * sign > 0 for c in changes) for sign in (-1, 1))
    row(bool(changes) or lost, after and not lost, "the size of the picture changed while the game ran", "; ".join(
        ([", ".join(f"to {int(c[3]) * 640}x{int(c[4]) * 360} in {float(c[6]) / 1000:.1f} s" for c in changes[:8])] if changes else [])
        + (["a size could not be made"] if lost else []) + ([] if after or not changes else ["no picture came after it"])
        + (["it did not go back up"] if down and not up else [])) or "it never did in this session")
    if parts:
        end, most = parts[-1], lambda k: max(x.get(k, 0) for x in parts)   # noqa: E731
        row(True, most("own_peak") < .95 * end["own_room"], "memory the game asked for", f"at most {most('own_peak')} of {end['own_room']} MB")
        rows.append(("----", "memory of the console", f"the system lets this program have {end['of']} MB" + (
            f"; all programs of its kind {end['pool']} MB, at most {max(most('pool_peak'), most('pool_taken'))} MB taken" if end.get("pool") else "")))
        view = (re.findall(r"R3HD_SWITCH_MEMORY .* view=(\w+)", text) or [""])[-1]
        reads = numbers(r"lectura emulada (\d+)", text)
        if view in ("code", "mirrors") and reads:          # a fault costs about 9 millionths of a second: 10,000 a second are a tenth of a core
            row(True, middle(reads) < 10000, "watched memory", f"{middle(reads):.0f} reads a second by fault in the middle, at most {max(reads):.0f}; the console " + (
                "took the new arrangement" if view == "code" else "refused the new arrangement (slow, but correct)"))
    # a console gives the program all its memory at the start, so there only the line above says something
    memory = [] if parts else numbers(r"memory_mb=(\d+)", text)
    room = numbers(r"budget_mb=(\d+)", text)
    if any(memory):
        most, limit = max(memory), max(room, default=0)
        row(True, not limit or most < limit * .95, "memory", f"at most {most:.0f} MB" + (f" of {limit:.0f}" if limit else ""))
    clocks = re.findall(r"relojes: CPU ([\d.]+) MHz, GPU ([\d.]+) MHz, memoria ([\d.]+) MHz.*?SoC ([\d.]+) C", text)
    clocks = [c for c in clocks if float(c[1])]          # an emulator has no clocks
    if clocks:
        most = [max(float(c[i]) for c in clocks) for i in range(3)]
        row(True, most[0] <= 1785 and most[1] <= 768 and most[2] <= 1600, "normal clocks", "" if most[1] <= 768 else "the console was overclocked")
        rows.append(("----", "clocks and heat", f"processor {max(float(c[0]) for c in clocks):.0f}, graphics {max(float(c[1]) for c in clocks):.0f}, memory "
                     f"{max(float(c[2]) for c in clocks):.0f} MHz; at most {max(float(c[3]) for c in clocks):.0f} degrees"))
        by_clock = collections.defaultdict(list)
        for m in re.finditer(r"\| juego ([\d.]+) fps[^\n]*(?:\n[^\n]*){1,4}?relojes: CPU ([\d.]+) MHz, GPU ([\d.]+) MHz, memoria ([\d.]+) MHz", text):
            fv, g = float(m[1]), float(m[3])
            if fv > 0 and g > 0:
                by_clock[f"{float(m[2]):.0f}/{g:.0f}/{float(m[4]):.0f}"].append(fv)
        if by_clock:
            summary = "; ".join(f"{k} MHz: {middle(v):.1f} fps (n={len(v)})" for k, v in by_clock.items())
            rows.append(("----", "speed by clocks", summary))
    sound = [int(v) for v in re.findall(r"M4 audio_output frames=\d+ nonzero=(\d+)", text)] + [int(v) for v in re.findall(r", (\d+)/\d+ buffers audout con PCM", text)]
    row(bool(sound), any(sound), "sound was sent", "" if any(sound) else "only silence")
    presses = [int(v, 16) for v in re.findall(r"M4 input_state .*?buttons=([0-9A-F]{4})", text)] + [
        int(v, 16) for v in re.findall(r"R3HD input first=\w+ seen=([0-9A-F]{5})", text)]
    kinds = bin(functools.reduce(operator.or_, presses, 0)).count("1")
    row(bool(chain), kinds > 0, "buttons arrived", f"{kinds} different ones" if kinds else "none")
    saves, bad = len(re.findall(r"M20 save commit result=ok", text)), re.findall(r"M20 save commit result=(?!ok)(.*)", text)
    row(bool(saves or bad), not bad, "saved", bad[0] if bad else f"{saves} times")
    loads = len(re.findall(r"XamContentClose caller=820E07F0 .*result=00000000", text))   # only the end of loading a save is there
    row(bool(loads), True, "a saved game was loaded", f"{loads} times" if loads else "")
    notes = [dict(re.findall(r"(\w+)=(\S+)", line)) for line in re.findall(r"^R3HD_DEVICE (.*)", text, re.M)]
    if notes:
        n = lambda k: [int(x[k]) for x in notes if x.get(k, "").lstrip("-").isdigit()] or [0]   # noqa: E731
        row(max(n("own_peak_mb")) > 0, not any(n("phone_low")), "memory of the device", f"the game at most {max(n('own_peak_mb'))} MB; at least {min(n('phone_free_mb'))} of "
            f"{max(n('phone_mb'))} MB stayed free" + ("; the device said that memory is short" if any(n("phone_low")) else ""))
        heat = ("normal", "slightly warm", "warm", "hot: the device slows down", "very hot", "too hot", "it shut down")
        row(True, max(n("heat")) < 3, "heat of the device", heat[min(max(*n("heat"), 0), 6)] + f"; battery {n('battery')[0]} to {n('battery')[-1]} percent")
        used = sorted({t for x in notes for t in x.get("touched", "-").split(",") if t != "-"})
        row(bool(used), "stick" in used and any(u.isupper() for u in used), "controls on the screen", ", ".join(used))
        if max(n("controllers")):
            rows.append(("----", "a real controller was connected", ""))
        row(len({x.get("start") for x in notes}) > 1 or 0 in n("front")[:-1], True, "left and came back, or started again", "")
    crash = re.search(r"==== (.+?) ====\n(hilo.*\n.*)", text) or re.search(r"(R3HD_CRASH.*|FATAL EXCEPTION.*|signal \d+ \(SIG\w+\).*|^end \S+ reason [456] .*)", text, re.M)
    crash = crash if crash and not re.match(r"[\d.]+ s \|", crash[1]) else None
    row(True, not crash, "no crash", crash[0][:300].replace("\n", " | ") if crash else "")
    ended = "exiting process (0)" in text or "R3HD_SESSION end" in text
    rows.append(("----", "the end", "closed in order" if ended else "ended from outside, or by itself"))
    errors = re.findall(r"\[(?:error|critical)\] (?:\[[^\]]*\] )*(.*)", text)
    for line, _ in collections.Counter(re.sub(r"\d+", "#", e)[:150] for e in errors).most_common(8):
        rows.append(("----", "error line", line))
    return rows


def read_desktop(text: str) -> list[tuple[str, str, str]]:
    """support_report.txt of the Windows and Linux packages (r3hd_installer.py support_report)."""
    has = {k: v.strip() for k, v in re.findall(r"^(\w+): (.*)$", text, re.M)}
    rows = [("----", "computer", has.get("os") or has.get("windows", "")), ("----", "version", has.get("version", ""))]

    def row(key: str, what: str, bad: str = r"$.") -> None:
        v = has.get(key, "")
        rows.append(("----" if not v else "FAIL" if re.search(bad, v) else "PASS", what, v))

    if has.get("outcome", "").startswith("start_failed"):
        rows.append(("FAIL", "the game started", has.get("start_error", "")))
    row("gpu_adapter", "graphics driver", "llvmpipe|Basic Render")
    row("gpu_driver", "driver version")
    row("swapchain", "a picture surface")
    row("levels", "play in a level")
    speed = re.match(r"([\d.]+) on average.*wanted ([\d.]+)", has.get("pictures_per_second", ""))
    rows.append((("PASS" if float(speed[1]) >= float(speed[2]) * .95 else "FAIL") if speed else "----", "speed", has.get("pictures_per_second", "")))
    for key, what in (("slow_seconds", "slow parts"), ("graphics_card_ms", "graphics card"), ("graphics_memory_mb", "graphics memory")):
        rows.append(("----", what, has.get(key, "")))
    row("sound", "sound was sent", "silence")
    row("buttons", "controller buttons arrived")
    row("saves", "saved", "FAILED")
    row("loads", "a saved game was loaded")
    row("resolution_changes", "the size of the picture changed while the game ran")
    row("clean_exit", "closed in order", "False")
    row("crash_record", "no crash", "True")
    return rows


def read_sessions(text: str) -> list[tuple[str, str, str]]:
    """The joined reports of several sessions (device_test.py): a fault in one counts, and so does what worked in one."""
    parts = [read_desktop(p) for p in re.split(r"(?m)^(?=.*support report \(format 1\)\s*$)", text) if "support report (format 1)" in p]
    if len(parts) < 2:
        return parts[0]
    rows = [("----", "sessions", str(len(parts)))]
    for what in dict.fromkeys(w for p in parts for _, w, _ in p):
        same = [(s, d) for p in parts for s, w, d in p if w == what]
        state = next((s for s in ("FAIL", "PASS") if any(x == s for x, _ in same)), "----")
        rows.append((state, what, " | ".join(dict.fromkeys(d for s, d in same if d and s == state))))
    return rows


def main() -> int:
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    text = text_of(Path(sys.argv[1]))
    rows = read_sessions(text) if "support report (format 1)" in text[:300] else read(text)
    for state, what, detail in rows:
        print(f"{state}  {what}{': ' + detail if detail else ''}")
    failed = sum(r[0] == "FAIL" for r in rows)
    print(f"READ_REPORT failed={failed} passed={sum(r[0] == 'PASS' for r in rows)}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
