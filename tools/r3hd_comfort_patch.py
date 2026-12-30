"""G6-P263 (D-490): Brightness and Vibration Strength (tools/r3hd_comfort.h). Replays after g6p245_hud_mask_patch.py.

1. Both renderers upload the display gamma ramp through r3hd_comfort::Ramp, and again after a live change.
2. InputSystem::SetState scales the two motors before any controller driver sees the request.
At 100 percent the same bytes are uploaded and the same request is passed on.
G6-P269 (D-495), Mono Sound and Sound in the Background:
3. The SDL sound driver hands each finished block to r3hd_comfort::Finish before it is measured and played.
4. Window::OnFocusUpdate notes whether another window has the keyboard.
G6-P287 (D-516), In the Background: Pause:
5. The renderer waits before it ends a picture, the sound worker before it asks the game for more.
"""
from m16_runtime_patch import install
from m8_runtime_patch import patch_once

INCLUDE = ('#include <rex/kernel/xboxkrnl/video.h>\n', '#include <rex/kernel/xboxkrnl/video.h>\n#include <rex/r3hd_comfort.h>\n')
SOURCE = ('''static_cast<const void*>(gamma_ramp_pwl_rgb())
                                           : static_cast<const void*>(gamma_ramp_256_entry_table()),
''', '''r3hd_comfort::Ramp(gamma_ramp_pwl_rgb(), true)  // G6-P263
                                           : r3hd_comfort::Ramp(gamma_ramp_256_entry_table(), false),
''')
EDITS = {
    'src/graphics/d3d12/command_processor.cpp': [
        INCLUDE,
        ('        // Upload the new gamma ramp, using the upload buffer for the current\n',
         '        if (r3hd_comfort::BrightnessMoved()) {  // G6-P263 (D-490)\n'
         '          gamma_ramp_256_entry_table_up_to_date_ = gamma_ramp_pwl_up_to_date_ = false;\n'
         '        }\n'
         '        // Upload the new gamma ramp, using the upload buffer for the current\n'),
        SOURCE,
    ],
    'src/graphics/vulkan/command_processor.cpp': [
        INCLUDE,
        ("        // Update the gamma ramp if it's out of date.\n",
         '        if (r3hd_comfort::BrightnessMoved()) {  // G6-P263 (D-490)\n'
         '          gamma_ramp_256_entry_table_current_frame_ = gamma_ramp_pwl_current_frame_ = UINT32_MAX;\n'
         '        }\n'
         "        // Update the gamma ramp if it's out of date.\n"),
        SOURCE,
    ],
    'src/audio/sdl/sdl_audio_driver.cpp': [
        ('#include <rex/audio/sdl/sdl_audio_driver.h>\n', '#include <rex/audio/sdl/sdl_audio_driver.h>\n#include <rex/r3hd_comfort.h>\n'),
        ("""            assert_unhandled_case(driver->sdl_device_channels_);
            break;
        }
      }
""", """            assert_unhandled_case(driver->sdl_device_channels_);
            break;
        }
        r3hd_comfort::Finish(data, channel_samples_, driver->sdl_device_channels_);  // G6-P269 (D-495)
      }
"""),
    ],
    'src/graphics/command_processor.cpp': [
        ('#include <rex/graphics/command_processor.h>\n', '#include <rex/graphics/command_processor.h>\n#include <rex/r3hd_comfort.h>\n'),
        ('''bool CommandProcessor::ExecutePacketType3_XE_SWAP(memory::RingBuffer* reader, uint32_t packet,
                                                  uint32_t count) {
  SCOPE_profile_cpu_f("gpu");
''', '''bool CommandProcessor::ExecutePacketType3_XE_SWAP(memory::RingBuffer* reader, uint32_t packet,
                                                  uint32_t count) {
  SCOPE_profile_cpu_f("gpu");
  r3hd_comfort::StandStill([this] { return worker_running_.load(); });  // G6-P287 (D-516)
'''),
    ],
    'src/audio/audio_system.cpp': [
        ('#include <rex/audio/audio_system.h>\n', '#include <rex/audio/audio_system.h>\n#include <rex/r3hd_comfort.h>\n'),
        ('''      auto index = result.second;

      auto global_lock = global_critical_region_.Acquire();
      uint32_t client_callback = 0;
''', '''      auto index = result.second;
      r3hd_comfort::StandStill([this] { return worker_running_.load(); });  // G6-P287 (D-516)

      auto global_lock = global_critical_region_.Acquire();
      uint32_t client_callback = 0;
'''),
    ],
    'src/ui/window.cpp': [
        ('#include <rex/ui/window.h>\n', '#include <rex/ui/window.h>\n#include <rex/r3hd_live.h>\n'),
        ('  has_focus_ = new_has_focus;\n', '  has_focus_ = new_has_focus;\n  R3HDLiveTable()->away = !new_has_focus;  // G6-P269 (D-495)\n'),
    ],
    'src/input/input_system.cpp': [
        ('#include <rex/m23_haptics.h>\n', '#include <rex/m23_haptics.h>\n#include <rex/r3hd_comfort.h>\n'),
        ('''  bool any_pad = false;
  bool any_synthetic = false;
  bool pad_rumbled = false;
''', '''  X_INPUT_VIBRATION scaled = *vibration;  // G6-P263 (D-490): Vibration Strength
  if (const int percent = r3hd_comfort::VibrationPercent(); percent != 100) {
    scaled.left_motor_speed = r3hd_comfort::Vibration(scaled.left_motor_speed, percent);
    scaled.right_motor_speed = r3hd_comfort::Vibration(scaled.right_motor_speed, percent);
  }
  bool any_pad = false;
  bool any_synthetic = false;
  bool pad_rumbled = false;
'''),
        ('    X_RESULT result = driver->SetDeviceVibration(id, vibration);\n',
         '    X_RESULT result = driver->SetDeviceVibration(id, &scaled);\n'),
    ],
}


def main() -> None:
    install('r3hd_comfort.h')
    for rel, edits in EDITS.items():
        patch_once(rel, edits)
    print('G6P263_COMFORT_PATCH_OK')


if __name__ == '__main__':
    main()
