#!/usr/bin/env python3
"""G6-P191: Idempotent SDK patch for strictly opt-in native 120 FPS vblank cadence.

Inert unless R3HD_EXP_NATIVE_120 is set to decoupled|sim_floor|sim_120 (and R3HD_EXP_FRAMEGEN is off).
Installs tools/g6p191_native120_vblank.h to external/rexglue-sdk/include/rex/ and patches
external/rexglue-sdk/src/graphics/graphics_system.cpp.
"""
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]
SDK = ROOT / "external" / "rexglue-sdk"
SRC_HEADER = ROOT / "tools" / "g6p191_native120_vblank.h"
DST_HEADER = SDK / "include" / "rex" / "g6p191_native120_vblank.h"
CAP_SRC = ROOT / "tools" / "g6p191_native120_capture.h"
CAP_DST = SDK / "include" / "rex" / "g6p191_native120_capture.h"
PACE_SRC = ROOT / "tools" / "g6p191_native120_pacer.h"
PACE_DST = SDK / "include" / "rex" / "g6p191_native120_pacer.h"
CFG_SRC = ROOT / "tools" / "g6p196_frame_rate_config.h"
CFG_DST = SDK / "include" / "rex" / "g6p196_frame_rate_config.h"
TARGET = SDK / "src" / "graphics" / "graphics_system.cpp"
CP = SDK / "src" / "graphics" / "command_processor.cpp"
PRESENTER = SDK / "src" / "ui" / "d3d12" / "d3d12_presenter.cpp"

CAP_INC_OLD = "#include <rex/r3hd_display_vsync.h>\n"
CAP_INC_NEW = (
    "#include <rex/r3hd_display_vsync.h>\n"
    "#include <rex/g6p191_native120_capture.h>\n"
    "#include <rex/g6p191_native120_pacer.h>\n"
)

PACE_CALL_OLD = "  const int64_t m24_present_start = m24ev::Enabled() ? m24ev::Now() : 0;  // M24: observation only\n"
PACE_CALL_NEW = (
    "  if (!r3hd_fg::HybridEnabled()) {\n"
    "    r3hd_native120::PaceBeforePresent(r3hdvsync::Enabled() ? 1 : 0);\n"
    "  }\n"
    "  const int64_t m24_present_start = m24ev::Enabled() ? m24ev::Now() : 0;  // M24: observation only\n"
)

CAP_BODY_OLD = (
    "  // End drawing to the back buffer.\n"
    "  D3D12_RESOURCE_BARRIER barrier_rtv_to_present;\n"
    "  barrier_rtv_to_present.Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;\n"
    "  barrier_rtv_to_present.Flags = D3D12_RESOURCE_BARRIER_FLAG_NONE;\n"
    "  barrier_rtv_to_present.Transition.pResource = back_buffer;\n"
    "  barrier_rtv_to_present.Transition.Subresource = D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES;\n"
    "  barrier_rtv_to_present.Transition.StateBefore = D3D12_RESOURCE_STATE_RENDER_TARGET;\n"
    "  barrier_rtv_to_present.Transition.StateAfter = D3D12_RESOURCE_STATE_PRESENT;\n"
    "  command_list->ResourceBarrier(1, &barrier_rtv_to_present);\n"
    "\n"
    "  // Execute and present.\n"
    "  command_list->Close();\n"
    "  ID3D12CommandList* execute_command_list = command_list;\n"
    "  provider_.GetDirectQueue()->ExecuteCommandLists(1, &execute_command_list);\n"
)
CAP_BODY_NEW = (
    "  if (!r3hd_native120_cap::Instance().CaptureIfArmed(\n"
    "          provider_.GetDevice(), provider_.GetDirectQueue(), command_list, back_buffer)) {\n"
    "    // End drawing to the back buffer.\n"
    "    D3D12_RESOURCE_BARRIER barrier_rtv_to_present;\n"
    "    barrier_rtv_to_present.Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;\n"
    "    barrier_rtv_to_present.Flags = D3D12_RESOURCE_BARRIER_FLAG_NONE;\n"
    "    barrier_rtv_to_present.Transition.pResource = back_buffer;\n"
    "    barrier_rtv_to_present.Transition.Subresource = D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES;\n"
    "    barrier_rtv_to_present.Transition.StateBefore = D3D12_RESOURCE_STATE_RENDER_TARGET;\n"
    "    barrier_rtv_to_present.Transition.StateAfter = D3D12_RESOURCE_STATE_PRESENT;\n"
    "    command_list->ResourceBarrier(1, &barrier_rtv_to_present);\n"
    "\n"
    "    // Execute and present.\n"
    "    command_list->Close();\n"
    "    ID3D12CommandList* execute_command_list = command_list;\n"
    "    provider_.GetDirectQueue()->ExecuteCommandLists(1, &execute_command_list);\n"
    "  }\n"
)

INC_OLD = "#include <rex/m16_vblank.h>\n"
INC_NEW = "#include <rex/m16_vblank.h>\n#include <rex/g6p191_native120_vblank.h>\n"

BODY_OLD = "        double refresh_rate_hz = std::max(1.0, double(float(video_mode.refresh_rate)));\n"
BODY_NEW = (
    "        double refresh_rate_hz = std::max(1.0, double(float(video_mode.refresh_rate)));\n"
    "        bool native120_conflict = false;\n"
    "        const double native120_hz = r3hd_native120::VblankHz(&native120_conflict);\n"
    "        if (native120_conflict) {\n"
    "          REXLOG_WARN(\"G6P191 native120 vblank REFUSED: incompatible with R3HD_EXP_FRAMEGEN=1\");\n"
    "        } else if (native120_hz > 0.0) {\n"
    "          refresh_rate_hz = native120_hz;\n"
    "          REXLOG_INFO(\"G6P191 native120 vblank_hz={:.1f}\", refresh_rate_hz);\n"
    "        }\n"
)


# G6-P196 (D-416): capped native modes run the exact-rational guest vblank grid with late-slot
# pull-in (g6p191_native120_vblank.h RunCappedVblankLoop); every other mode keeps the pinned loop.
LOOP_OLD = "        uint64_t last_frame_time = chrono::Clock::QueryGuestTickCount();\n"
LOOP_NEW = (
    "        uint64_t last_frame_time = chrono::Clock::QueryGuestTickCount();\n"
    "        if (!native120_conflict && native120_hz > 0.0 && m16vb::Precise() &&\n"
    "            r3hd_native120::VblankRateX2() != 0) {\n"
    "          REXLOG_INFO(\"G6P196 native_vblank grid=rational rate_x2={} pullin={}\",\n"
    "                      r3hd_native120::VblankRateX2(), r3hd_native120::PullInEnabled() ? 1 : 0);\n"
    "          r3hd_native120::RunCappedVblankLoop(\n"
    "              [this] { return bool(vsync_worker_running_); },\n"
    "              [this] {\n"
    "                MarkVblank();\n"
    "                m16vb::SignalVblank();\n"
    "              },\n"
    "              [guest_tick_frequency](uint64_t late_ticks) { m16vb::Late(late_ticks, guest_tick_frequency); },\n"
    "              [] { return chrono::Clock::QueryGuestTickCount(); },\n"
    "              [] { return bool(REXCVAR_GET(vsync)); }, guest_tick_frequency,\n"
    "              r3hd_native120::VblankRateX2(), m16vb::SpinUs());\n"
    "          return 0;\n"
    "        }\n"
)
# G6-P198 (D-420): Unlimited sleeps on the high-resolution timer instead of the M16 final spin,
# which never slept at the 2000 Hz ceiling interval (g6p191_native120_vblank.h).
UNL_OLD = (
    "          if (m16vb::Precise() && REXCVAR_GET(vsync)) {\n"
    "            // M16 (D-043): wake at the next deadline instead of polling every millisecond.\n"
)
UNL_NEW = (
    "          if (m16vb::Precise() && REXCVAR_GET(vsync) && r3hd_native120::UnlimitedVblankSleepOnly()) {\n"
    "            // G6-P198 (D-420): Unlimited ceiling signal, timer sleep only (no final spin).\n"
    "            r3hd_native120::SleepUntilVblank(last_frame_time + interval_ticks, guest_tick_frequency,\n"
    "                                             [] { return chrono::Clock::QueryGuestTickCount(); });\n"
    "          } else if (m16vb::Precise() && REXCVAR_GET(vsync)) {\n"
    "            // M16 (D-043): wake at the next deadline instead of polling every millisecond.\n"
)
CP_INC_OLD = "#include <rex/m16_vblank.h>\n"
CP_INC_NEW = "#include <rex/m16_vblank.h>\n#include <rex/g6p191_native120_vblank.h>\n"
CP_WAIT_OLD = "          if (!m16vb::RegisterWait(wait, is_memory, poll_reg_addr)) {\n"
CP_WAIT_NEW = (
    "          r3hd_native120::CpWaitBegin();  // G6-P196: late-slot pull-in request\n"
    "          const bool r3hd_m16_waited = m16vb::RegisterWait(wait, is_memory, poll_reg_addr);\n"
    "          r3hd_native120::CpWaitEnd();\n"
    "          if (!r3hd_m16_waited) {\n"
)


def apply() -> int:
    DST_HEADER.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(SRC_HEADER, DST_HEADER)
    shutil.copyfile(CFG_SRC, CFG_DST)
    shutil.copyfile(CAP_SRC, CAP_DST)
    shutil.copyfile(PACE_SRC, PACE_DST)
    raw = TARGET.read_bytes()
    crlf = b"\r\n" in raw
    txt = raw.decode("utf-8").replace("\r\n", "\n")

    if "g6p191_native120_vblank.h" not in txt:
        assert txt.count(INC_OLD) == 1, "m16_vblank.h include anchor not found"
        txt = txt.replace(INC_OLD, INC_NEW, 1)
    if "r3hd_native120::VblankHz" not in txt:
        assert txt.count(BODY_OLD) == 1, "refresh_rate_hz anchor not found"
        txt = txt.replace(BODY_OLD, BODY_NEW, 1)
    if "r3hd_native120::RunCappedVblankLoop" not in txt:
        assert txt.count(LOOP_OLD) == 1, "last_frame_time anchor not found"
        txt = txt.replace(LOOP_OLD, LOOP_NEW, 1)
    if "r3hd_native120::UnlimitedVblankSleepOnly" not in txt:
        assert txt.count(UNL_OLD) == 1, "pinned precise-wait anchor not found"
        txt = txt.replace(UNL_OLD, UNL_NEW, 1)

    out = txt.replace("\n", "\r\n") if crlf else txt
    TARGET.write_bytes(out.encode("utf-8"))

    craw = CP.read_bytes()
    ccrlf = b"\r\n" in craw
    ctxt = craw.decode("utf-8").replace("\r\n", "\n")
    if "g6p191_native120_vblank.h" not in ctxt:
        assert ctxt.count(CP_INC_OLD) == 1, "command processor m16 include anchor not found"
        ctxt = ctxt.replace(CP_INC_OLD, CP_INC_NEW, 1)
    if "r3hd_native120::CpWaitBegin" not in ctxt:
        assert ctxt.count(CP_WAIT_OLD) == 1, "m16 RegisterWait anchor not found"
        ctxt = ctxt.replace(CP_WAIT_OLD, CP_WAIT_NEW, 1)
    cout = ctxt.replace("\n", "\r\n") if ccrlf else ctxt
    CP.write_bytes(cout.encode("utf-8"))

    praw = PRESENTER.read_bytes()
    pcrlf = b"\r\n" in praw
    ptxt = praw.decode("utf-8").replace("\r\n", "\n")
    if "g6p191_native120_capture.h" not in ptxt:
        assert ptxt.count(CAP_INC_OLD) == 1, "r3hd_display_vsync.h include anchor not found"
        ptxt = ptxt.replace(CAP_INC_OLD, CAP_INC_NEW, 1)
    elif "g6p191_native120_pacer.h" not in ptxt:
        ptxt = ptxt.replace(
            "#include <rex/g6p191_native120_capture.h>\n",
            "#include <rex/g6p191_native120_capture.h>\n#include <rex/g6p191_native120_pacer.h>\n",
            1,
        )
    if "r3hd_native120_cap::Instance" not in ptxt:
        assert ptxt.count(CAP_BODY_OLD) == 1, "backbuffer barrier anchor not found"
        ptxt = ptxt.replace(CAP_BODY_OLD, CAP_BODY_NEW, 1)
    if "r3hd_native120::PaceBeforePresent" not in ptxt:
        assert ptxt.count(PACE_CALL_OLD) == 1, "m24_present_start anchor not found"
        ptxt = ptxt.replace(PACE_CALL_OLD, PACE_CALL_NEW, 1)
    pout = ptxt.replace("\n", "\r\n") if pcrlf else ptxt
    PRESENTER.write_bytes(pout.encode("utf-8"))

    print("G6P191_NATIVE120_PATCH_OK")
    return 0


def revert() -> int:
    if DST_HEADER.exists():
        DST_HEADER.unlink()
    if CAP_DST.exists():
        CAP_DST.unlink()
    if PACE_DST.exists():
        PACE_DST.unlink()
    raw = TARGET.read_bytes()
    crlf = b"\r\n" in raw
    txt = raw.decode("utf-8").replace("\r\n", "\n")
    txt = (txt.replace(UNL_NEW, UNL_OLD).replace(LOOP_NEW, LOOP_OLD).replace(INC_NEW, INC_OLD)
           .replace(BODY_NEW, BODY_OLD))
    out = txt.replace("\n", "\r\n") if crlf else txt
    TARGET.write_bytes(out.encode("utf-8"))
    craw = CP.read_bytes()
    ccrlf = b"\r\n" in craw
    ctxt = craw.decode("utf-8").replace("\r\n", "\n")
    ctxt = ctxt.replace(CP_WAIT_NEW, CP_WAIT_OLD).replace(CP_INC_NEW, CP_INC_OLD)
    CP.write_bytes((ctxt.replace("\n", "\r\n") if ccrlf else ctxt).encode("utf-8"))

    praw = PRESENTER.read_bytes()
    pcrlf = b"\r\n" in praw
    ptxt = praw.decode("utf-8").replace("\r\n", "\n")
    ptxt = ptxt.replace(CAP_INC_NEW, CAP_INC_OLD).replace("#include <rex/g6p191_native120_pacer.h>\n", "")
    ptxt = ptxt.replace(CAP_BODY_NEW, CAP_BODY_OLD).replace(PACE_CALL_NEW, PACE_CALL_OLD)
    pout = ptxt.replace("\n", "\r\n") if pcrlf else ptxt
    PRESENTER.write_bytes(pout.encode("utf-8"))

    print("G6P191_NATIVE120_REVERT_OK")
    return 0


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "revert":
        sys.exit(revert())
    sys.exit(apply())
