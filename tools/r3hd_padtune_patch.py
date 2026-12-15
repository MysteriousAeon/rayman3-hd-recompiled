"""Replay after r3hd_mouse_patch.py at the same pin: controller stick deadzones and camera sensitivity (G6-P205, D-432).
Idempotent. Every insert is anchored on text that stays contiguous for the earlier patches' own `after` checks
(src/input/input_system.cpp is not reset by the replay).

Installed header: r3hd_padtune.h (SDK-free; tools/r3hd_padtune_test.cpp tests it).
  * src/input/input_system.cpp: GetState applies the deadzones (of the physical sticks) and the camera time (of the
    guest right stick) to every non-synthetic device, after the D-115 / D-116 controller map and before the merge, so
    the keyboard, the mouse camera and the NOP device never pass through it. The default configuration is not applied
    at all. The camera time reads D-138's published gameplay fact and D-145's Look Mode fact (r3hd_mouse.h), which
    VdSwap writes once per guest frame from read-only guest words. The factory logs one
    `R3HD padtune state=default|custom|invalid left_deadzone=.. right_deadzone=.. camera=..` line in every run.
  * src/kernel/xam/xam_input.cpp (reset to the pin by the M2 replay): with R3HD_NONINTRUSIVE and R3HD_PADTUNE_TEST a
    hidden run's scheduled pad state passes through the same deadzones and camera time (test only;
    tools/r3hd_padtune_game.py), with a bounded `R3HD padtune_test push polls=.. turning=..` line per held push.
The SDL driver, rumble, keystrokes (GetKeystroke), triggers and the guest are not touched. No generated code, no guest
memory write, no new device output.
"""
from m3_runtime_patch import SDK
from m8_runtime_patch import patch_once
from m16_runtime_patch import install

SYSTEM = 'src/input/input_system.cpp'
XAM = 'src/kernel/xam/xam_input.cpp'

INCLUDE_AT = '#include <rex/r3hd_padmap.h>\n'
INCLUDES = '#include <rex/r3hd_padmap.h>\n#include <rex/r3hd_mouse.h>\n#include <rex/r3hd_padtune.h>\n'

OBSERVE = '    active_devices_.Observe(user_index, id, state.gamepad);\n'
STATE_TUNE = (
    '    // G6-P205 (D-432): the stick deadzones (of the physical sticks) and the camera sensitivity (of the guest right\n'
    '    // stick), physical pads only, after the controller map; the defaults are not applied at all.\n'
    '    if (const DeviceInfo* info = DeviceInfoFor(id);\n'
    '        info && !info->synthetic && !r3hd_padtune::Get().Default()) {\n'
    '      int16_t lx = state.gamepad.thumb_lx, ly = state.gamepad.thumb_ly;\n'
    '      int16_t rx = state.gamepad.thumb_rx, ry = state.gamepad.thumb_ry;\n'
    '      r3hd_padtune::Get().ApplyDeadzones(lx, ly, rx, ry, r3hd_padmap::Get().SticksSwapped());\n'
    '      const bool camera_live = r3hd_mouse::Gameplay(r3hd_mouse::Context()) && !r3hd_mouse::LookMode();\n'
    '      rx = r3hd_padtune::Camera().Apply(user_index, rx, camera_live);\n'
    '      state.gamepad.thumb_lx = lx, state.gamepad.thumb_ly = ly;\n'
    '      state.gamepad.thumb_rx = rx, state.gamepad.thumb_ry = ry;\n'
    '    }\n')

# Before the D-115 factory line (its block and the factory's end stay contiguous for r3hd_padmap_patch.py).
PADMAP_LOG = '  {  // D-115: the controller button map of this launch (configuration, never a press)\n'
FACTORY_LOG = (
    '  {  // G6-P205 (D-432): the stick deadzones and camera sensitivity of this launch (configuration, never a press)\n'
    '    const auto& tune = r3hd_padtune::Get();\n'
    '    REXLOG_INFO("R3HD padtune state={} {}", r3hd_padtune::StateName(tune.state), r3hd_padtune::Describe(tune));\n'
    '  }\n')

M16_FILTER = '    if (m16sysui::Filter(s.buttons)) {\n'
TEST_TUNE = (
    '    if (r3hd_padtune::ScheduleTest()) {  // G6-P205 (test only): the scheduled state as a physical pad\'s\n'
    '      int16_t lx = s.lx, ly = s.ly, rx = s.rx, ry = s.ry;\n'
    '      r3hd_padtune::Get().ApplyDeadzones(lx, ly, rx, ry, r3hd_padmap::Get().SticksSwapped());\n'
    '      if (input_state) {\n'
    '        const bool camera_live = r3hd_mouse::Gameplay(r3hd_mouse::Context()) && !r3hd_mouse::LookMode();\n'
    '        const int16_t sent = r3hd_padtune::Camera().Apply(actual_user_index, rx, camera_live);\n'
    '        static int padtune_polls = 0, padtune_turning = 0, padtune_lines = 0;\n'
    '        const bool held = camera_live && (rx >= r3hd_padtune::kTitleDeadzone || rx <= -r3hd_padtune::kTitleDeadzone);\n'
    '        if (held) {\n'
    '          ++padtune_polls;\n'
    '          padtune_turning += sent != 0;\n'
    '        } else if (padtune_polls) {\n'
    '          if (padtune_lines < 64) {\n'
    '            ++padtune_lines;\n'
    '            REXLOG_INFO("R3HD padtune_test push polls={} turning={} duty={}", padtune_polls, padtune_turning,\n'
    '                        r3hd_padtune::Camera().Duty());\n'
    '          }\n'
    '          padtune_polls = padtune_turning = 0;\n'
    '        }\n'
    '        rx = sent;\n'
    '      }\n'
    '      s.lx = lx, s.ly = ly, s.rx = rx, s.ry = ry;\n'
    '    }\n')

if __name__ == '__main__':
    install('r3hd_padtune.h')
    patch_once(SYSTEM, [
        (INCLUDE_AT, INCLUDES),
        (OBSERVE, STATE_TUNE + OBSERVE),
        (PADMAP_LOG, FACTORY_LOG + PADMAP_LOG),
    ])
    patch_once(XAM, [
        (INCLUDE_AT, INCLUDES),
        (M16_FILTER, TEST_TUNE + M16_FILTER),
    ])
