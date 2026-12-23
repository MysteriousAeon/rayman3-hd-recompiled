// DualSense output glue for the SDK's SDL input driver (D-102). Installed into the SDK as <rex/r3hd_ds_sdl.h> by
// tools/r3hd_dualsense_patch.py and included by src/input/sdl/sdl_input_driver.cpp only. The decisions are the
// tested policy of <rex/r3hd_dualsense.h>; the guest facts come from <rex/r3hd_ds_state.h> (VdSwap). Output reaches
// a pad only when it is a DualSense (SDL type PS5, Sony 054C, product 0CE6 / 0DF2), the session is not a hidden run
// (M23 gate: a hidden run opens no physical pad at all) and the person turned the option on.
#pragma once

#include <SDL3/SDL.h>

#include <atomic>
#include <cstdint>
#include <cstring>
#include <vector>

#include <rex/logging.h>
#include <rex/m23_haptics.h>
#include <rex/r3hd_ds_speaker.h>   // D-141: focus and close requests for the controller speaker
#include <rex/r3hd_ds_state.h>
#include <rex/r3hd_dualsense.h>
#include <rex/r3hd_padmap.h>  // D-116: installed by r3hd_padmap_patch.py, which runs before the build compiles

namespace r3hd_ds {

inline bool IsDualSense(SDL_Gamepad* pad) {
  const uint16_t product = SDL_GetGamepadProduct(pad);
  return SDL_GetGamepadType(pad) == SDL_GAMEPAD_TYPE_PS5 && SDL_GetGamepadVendor(pad) == 0x054C &&
         (product == 0x0CE6 || product == 0x0DF2);
}

inline bool IsXInputStyle(SDL_Gamepad* pad) {
  const SDL_GamepadType t = SDL_GetGamepadType(pad);
  return t == SDL_GAMEPAD_TYPE_XBOX360 || t == SDL_GAMEPAD_TYPE_XBOXONE;
}

inline bool IsBluetooth(SDL_Gamepad* pad) {
  return SDL_GetGamepadConnectionState(pad) == SDL_JOYSTICK_CONNECTION_WIRELESS;
}

// Window focus as the window reports it (OnGotFocus / OnLostFocus, D-105). The driver's is_active() only says that
// no host overlay captures input: it stays true behind another window after Alt+Tab.
inline std::atomic<bool>& WindowFocus() {
  static std::atomic<bool> focus{false};
  return focus;
}

// Per pad: what the policy holds plus a few counters for the summary line at close.
struct PadOutput {
  Policy policy;
  bool dualsense = false;
  bool bluetooth = false;
  uint32_t light_writes = 0, light_restores = 0, trigger_writes = 0;
  bool light_failed_logged = false, trigger_failed_logged = false;
  bool trigger_side = false;  // the side the last trigger report went to (true: L2)
  // D-141 / E-332: the controller speaker's audio route as this pad last received it.
  uint32_t route_seen = 0, route_writes = 0;
  bool routed = false, route_failed_logged = false;
};

// One audio-route report (r3hd_ds_speaker::RouteBlock): speaker route or path 0.
inline bool SendRoute(SDL_Gamepad* pad, PadOutput& o, bool speaker) {
  uint8_t block[r3hd_ds_speaker::kRouteBlockBytes];
  r3hd_ds_speaker::RouteBlock(speaker, block);
  if (!SDL_SendGamepadEffect(pad, block, sizeof(block))) {
    if (!o.route_failed_logged) REXLOG_WARN("R3HD ds_speaker route=failed error={}", SDL_GetError());
    o.route_failed_logged = true;
    return false;
  }
  o.routed = speaker;
  ++o.route_writes;
  REXLOG_INFO("R3HD ds_speaker route={} writes={}", speaker ? "speaker" : "default", o.route_writes);
  return true;
}

// The route the speaker worker asked for (r3hd_ds_speaker::Route), written to a USB DualSense when it changed and
// acknowledged to the worker. A Bluetooth pad has no audio endpoint (the worker finds none) and is left alone.
inline void StepRoute(SDL_Gamepad* pad, PadOutput& o) {
  if (o.bluetooth) return;
  r3hd_ds_speaker::RouteState& r = r3hd_ds_speaker::Route();
  const uint32_t w = r.wanted.load();
  if (w == o.route_seen) return;
  o.route_seen = w;
  const bool speaker = (w & 1) != 0;
  if (speaker == o.routed || SendRoute(pad, o, speaker)) r.written.store(w);
}

// One trigger effect (EffectBlock): R2's, or L2's when the controller map exchanges the triggers (D-116), so the
// resistance is on the trigger that locks on. G6-P221: the map can change while the game runs, so the side of the
// last report is kept and Step clears it before the other side is armed.
inline bool SendTrigger(SDL_Gamepad* pad, const Trigger& t, bool left) {
  uint8_t block[47];
  EffectBlock(t, left, block);
  return SDL_SendGamepadEffect(pad, block, sizeof(block));
}

// Every request is one SDL call that queues one output report (D-105): the light bar is given back by writing the
// idle colour the policy chose, never by SDL_SetGamepadPlayerIndex (at SDL 3.5.0 a no-op for the pad's own index).
inline void Apply(SDL_Gamepad* pad, PadOutput& o, const Output& out) {
  if (out.set_light) {
    if (SDL_SetGamepadLED(pad, out.light.r, out.light.g, out.light.b)) {
      if (out.restore_light) {
        ++o.light_restores;
      } else if (o.light_writes++ == 0) {
        REXLOG_INFO("R3HD dualsense light=set first=1");
      }
    } else {
      o.policy.FailedLight();
      if (!o.light_failed_logged) REXLOG_WARN("R3HD dualsense light=unsupported error={}", SDL_GetError());
      o.light_failed_logged = true;
    }
  }
  if (out.send_trigger) {
    if (SendTrigger(pad, out.trigger, o.trigger_side)) {
      if (o.trigger_writes++ == 0) REXLOG_INFO("R3HD dualsense trigger=written first=1");
    } else {
      o.policy.FailedTrigger();
      if (!o.trigger_failed_logged) REXLOG_WARN("R3HD dualsense trigger=unsupported error={}", SDL_GetError());
      o.trigger_failed_logged = true;
    }
  }
}

// One step for the pad the title just polled. `all` = every open pad (an XInput-style pad beside a DualSense
// means DS4Windows / DSX / Steam Input or a second controller: no output).
// R2 itself is not an input of the policy (D-105): the resistance is armed before R2 moves.
template <typename Pad>
void Step(Pad& pad, const std::vector<Pad>& all, int player_index, bool input_active) {
  if (m23haptics::Suppressed()) return;
  PadOutput& o = pad.ds;
  if (!o.dualsense) return;
  StepRoute(pad.sdl, o);
  const Settings s = state::Configured();
  static std::atomic<bool> logged{false};
  if (s.trigger && !logged.exchange(true)) {
    REXLOG_INFO("R3HD dualsense trigger_strength={} force={}", s.trigger_strength, TriggerForce(s));
  }
  if (const bool side = r3hd_padmap::Get().TriggersSwapped(); side != o.trigger_side) {
    if (o.policy.TriggerOn()) SendTrigger(pad.sdl, ClearTrigger(), o.trigger_side);
    o.policy.ForgetTrigger();
    o.trigger_side = side;
  }
  Device d;
  d.attached = true;
  d.dualsense = true;
  d.bluetooth = o.bluetooth;
  for (const auto& other : all) d.remapper_suspected |= IsXInputStyle(other.sdl);
  const state::Guest g = state::Read();
  State st;
  st.focused = input_active && WindowFocus().load();
  st.gameplay = g.gameplay;
  st.world = g.world;
  st.power = g.power;
  st.player_index = player_index;
  st.now_ms = static_cast<uint32_t>(SDL_GetTicks());
  Apply(pad.sdl, o, o.policy.Step(d, s, st));
}

// Gives every pad back (focus loss, which the close path also sends before its hard exit, and OnClosing). SDL hands
// HID output to its rumble thread; when something was queued, wait a bounded moment so it is written before a
// closing process ends (two reports at most per pad; the thread writes them within a few milliseconds).
template <typename Pad>
void ReleaseAll(std::vector<Pad>& pads, const char* reason) {
  if (m23haptics::Suppressed()) return;
  bool queued = false;
  for (size_t i = 0; i < pads.size(); ++i) {
    PadOutput& o = pads[i].ds;
    if (!o.dualsense) continue;
    const Output out = o.policy.Release(static_cast<int>(i));
    queued |= out.set_light || out.send_trigger;
    Apply(pads[i].sdl, o, out);
    // E-332: path 0 back on the pad now; whatever the worker asked so far counts as seen (it asks again at its next
    // activation).
    if (o.routed && !o.bluetooth) queued |= SendRoute(pads[i].sdl, o, false);
    o.route_seen = r3hd_ds_speaker::Route().wanted.load();
    REXLOG_INFO("R3HD dualsense release reason={} light_writes={} light_restores={} trigger_writes={}", reason,
                o.light_writes, o.light_restores, o.trigger_writes);
  }
  if (queued) SDL_Delay(50);
}

// After SDL_SetGamepadPlayerIndex renumbered the pads.
template <typename Pad>
void Renumbered(Pad& pad, int player_index) {
  if (m23haptics::Suppressed() || !pad.ds.dualsense) return;
  Apply(pad.sdl, pad.ds, pad.ds.policy.Renumbered(player_index));
}

}  // namespace r3hd_ds
