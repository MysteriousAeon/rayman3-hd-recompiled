#include <cstdio>
#include <cstdlib>
#include <latch>
#include <string>
#include <string_view>
#include <thread>
#include <vector>

namespace rex::input::sdl {
namespace {
struct Schedule {
  std::latch older_at_lock{1};
  std::latch resume_older{1};
};
thread_local Schedule* schedule = nullptr;

void PauseBeforeControllerLock() {
  if (schedule) {
    schedule->older_at_lock.count_down();
    schedule->resume_older.wait();
  }
}
}  // namespace
}  // namespace rex::input::sdl

#include "driver.inc"
// The launch hook also starts the live settings session (r3hd_live_apply_test.cpp) and completes the prepared shaders
// (r3hd_first_shaders_test.cpp); neither has a part in the pad order.
void StartLiveSettings() {}
void CompleteShaderStorage() {}
#include "launch.inc"
#include <rex/input/input_system.h>

namespace {
using namespace rex;
using namespace rex::input;
using namespace rex::input::sdl;
using r3hd_prompts::Style;

int checks = 0;
int failures = 0;

void Check(bool passed, const char* name) {
  ++checks;
  failures += !passed;
  std::printf("%s %s\n", passed ? "PASS" : "FAIL", name);
  std::fflush(stdout);
}

void Require(bool ok, const char* message) {
  if (!ok) {
    std::fprintf(stderr, "Harness error: %s (%s)\n", message, SDL_GetError());
    std::exit(2);
  }
}

SDL_Event Device(SDL_EventType type, SDL_JoystickID id) {
  SDL_Event event{};
  event.gdevice = {type, 0, 0, id};
  return event;
}

SDL_Event Button(SDL_JoystickID id, bool down) {
  SDL_Event event{};
  event.gbutton.type = down ? SDL_EVENT_GAMEPAD_BUTTON_DOWN : SDL_EVENT_GAMEPAD_BUTTON_UP;
  event.gbutton.which = id;
  event.gbutton.button = SDL_GAMEPAD_BUTTON_SOUTH;
  event.gbutton.down = down;
  return event;
}

SDL_Event Axis(SDL_JoystickID id, Sint16 value) {
  SDL_Event event{};
  event.gaxis.type = SDL_EVENT_GAMEPAD_AXIS_MOTION;
  event.gaxis.which = id;
  event.gaxis.axis = SDL_GAMEPAD_AXIS_LEFTX;
  event.gaxis.value = value;
  return event;
}

struct VirtualPad {
  SDLInputDriver* driver;
  int callback_posts = 0;
  bool post_on_player_index = false;
};

void SDLCALL OnPlayerIndex(void* context, int) {
  auto& pad = *static_cast<VirtualPad*>(context);
  if (pad.post_on_player_index) {
    pad.post_on_player_index = false;
    // SDL calls this during a handler's player-index update. Model the watch
    // forwarding an event back while the controller lock is already held.
    pad.driver->HandleEvent(Device(SDL_EVENT_JOYSTICK_ADDED, 0));
    ++pad.callback_posts;
  }
}

SDL_JoystickID Attach(VirtualPad& pad, Uint16 vendor, Uint16 product, const char* type) {
  SDL_VirtualJoystickDesc desc;
  SDL_INIT_INTERFACE(&desc);
  desc.type = SDL_JOYSTICK_TYPE_GAMEPAD;
  desc.naxes = SDL_GAMEPAD_AXIS_COUNT;
  desc.nbuttons = SDL_GAMEPAD_BUTTON_COUNT;
  desc.vendor_id = vendor;
  desc.product_id = product;
  desc.name = "G6-P152 virtual pad";
  desc.userdata = &pad;
  desc.SetPlayerIndex = OnPlayerIndex;
  const auto id = SDL_AttachVirtualJoystick(&desc);
  Require(id != 0 && SDL_IsJoystickVirtual(id), "attach virtual gamepad");
  char guid[33]{};
  SDL_GUIDToString(SDL_GetJoystickGUIDForID(id), guid, sizeof(guid));
  const std::string mapping = std::string(guid) + ",G6-P152 virtual pad,a:b0,leftx:a0,type:" + type + ",";
  Require(SDL_AddGamepadMapping(mapping.c_str()) >= 0, "set virtual gamepad type");
  return id;
}

std::vector<DeviceInfo> Enumerate(SDLInputDriver& driver) {
  std::vector<DeviceInfo> devices;
  driver.EnumerateDevices(devices);
  return devices;
}

// Pause A precisely at the controller acquisition. B is free to drain its
// newly queued work before A resumes. Both use the real EnumerateDevices path.
std::vector<DeviceInfo> Interleave(SDLInputDriver& driver, const SDL_Event& older,
                                   const SDL_Event& newer) {
  Schedule gate;
  driver.HandleEvent(older);
  std::thread a([&] {
    schedule = &gate;
    Enumerate(driver);
  });
  gate.older_at_lock.wait();
  driver.HandleEvent(newer);
  const auto at_b = Enumerate(driver);
  gate.resume_older.count_down();
  a.join();
  return at_b;
}

void Preference(const char* value) {
  Require(_putenv_s("R3HD_BUTTON_PROMPTS", value) == 0, "set prompt preference");
}

std::string_view EffectivePrompt() {
  const char* value = std::getenv("R3HD_BUTTON_PROMPTS_EFFECTIVE");
  return value ? value : "";
}

X_INPUT_STATE State(InputSystem& input, uint32_t user) {
  X_INPUT_STATE state{};
  Require(input.GetState(user, &state) == X_ERROR_SUCCESS, "read assigned player");
  return state;
}
}  // namespace

int main() {
  for (const auto* hint : {SDL_HINT_JOYSTICK_HIDAPI, SDL_HINT_JOYSTICK_RAWINPUT,
                           SDL_HINT_JOYSTICK_GAMEINPUT, SDL_HINT_JOYSTICK_DIRECTINPUT,
                           SDL_HINT_XINPUT_ENABLED, SDL_HINT_JOYSTICK_WGI}) {
    Require(SDL_SetHintWithPriority(hint, "0", SDL_HINT_OVERRIDE), "disable physical SDL backend");
  }
  Require(SDL_Init(SDL_INIT_GAMEPAD), "initialize virtual-only SDL gamepad subsystem");
  int count = -1;
  SDL_free(SDL_GetJoysticks(&count));
  Require(count == 0, "joystick inventory must be empty before attaching virtual pads");

  InputSystem input(nullptr);
  auto owned = std::make_unique<SDLInputDriver>(nullptr, 0);
  auto& driver = *owned;
  // No window or UI pump. Inject into the same queue entry point as the SDL watch.
  driver.sdl_events_initialized_ = driver.SDL_Gamepad_initialized_ = true;
  driver.sdl_pumpevents_queued_ = true;
  input.AddDriver(std::move(owned));
  input.SetDeviceAssignment(std::make_unique<SlotAssignment>());
  VirtualPad primary{&driver}, survivor{&driver}, replacement{&driver};

  Require(_putenv_s("R3HD_NONINTRUSIVE", "") == 0, "use real SDL identity snapshot");
  const auto ps = Attach(primary, 0x054c, 0x0ce6, "ps5");
  Require(SDL_GetGamepadTypeForID(ps) == SDL_GAMEPAD_TYPE_PS5, "virtual DualSense type");
  Preference("");
  // G6-P227 acceptance 1 (D-454): PlayStation is published only with this launch's artwork plan; without one the game
  // keeps its Xbox artwork, so Xbox is published and the host pages say so.
  Require(_putenv_s("R3HD_BUTTON_PROMPTS_PLAN", "") == 0, "no artwork plan");
  PublishLaunchStyle();
  Check(EffectivePrompt() == "xbox", "Auto with virtual DualSense but no artwork plan publishes Xbox");
  Require(_putenv_s("R3HD_BUTTON_PROMPTS_PLAN", "plan.txt") == 0, "an artwork plan");
  PublishLaunchStyle();
  Check(EffectivePrompt() == "playstation",
        "default Auto with virtual DualSense at launch publishes PlayStation");
  Preference("xbox");
  Check(r3hd_prompts::RuntimeLaunchStyle() == Style::Xbox, "manual Xbox overrides DualSense");
  Preference("auto");
  Require(_putenv_s("R3HD_NONINTRUSIVE", "1") == 0, "suppress output for dispatch tests");

  auto* joystick = SDL_OpenJoystick(ps);
  Require(joystick && SDL_SetJoystickPlayerIndex(joystick, 3), "seed a different virtual player index");
  SDL_CloseJoystick(joystick);
  primary.post_on_player_index = true;
  Interleave(driver, Device(SDL_EVENT_GAMEPAD_ADDED, ps), Button(ps, true));
  const auto original = Enumerate(driver);
  Require(original.size() == 1, "driver opened the original virtual controller");
  auto state = State(input, 0);
  Check(state.gamepad.buttons == X_INPUT_GAMEPAD_A, "first button input survives deferred add");
  Check(primary.callback_posts == 1, "SDL player-index callback can enqueue during dispatch");
  driver.HandleEvent(Button(ps, false));
  Require(State(input, 0).gamepad.buttons == 0, "start press/release case neutral");
  Interleave(driver, Button(ps, true), Button(ps, false));
  state = State(input, 0);
  std::printf("  final buttons=0x%04x\n", unsigned(state.gamepad.buttons));
  Check(state.gamepad.buttons == 0, "newer release wins over older press");
  Interleave(driver, Axis(ps, 24000), Axis(ps, 0));
  state = State(input, 0);
  std::printf("  final left X=%d\n", int(state.gamepad.thumb_lx));
  Check(state.gamepad.thumb_lx == 0, "newer center wins over older axis displacement");
  Check(Enumerate(driver).front().id == original.front().id, "polling preserves original driver ID");

  const auto second = Attach(survivor, 0x045e, 0x028e, "xbox360");
  driver.HandleEvent(Device(SDL_EVENT_GAMEPAD_ADDED, second));
  driver.HandleEvent(Axis(second, 15000));
  const auto survivor_id = Enumerate(driver).back().id;
  Require(State(input, 1).gamepad.thumb_lx == 15000, "survivor owns player 1");
  const auto next = Attach(replacement, 0x045e, 0x028e, "xbox360");
  driver.HandleEvent(Button(ps, true));
  Require(State(input, 0).gamepad.buttons == X_INPUT_GAMEPAD_A, "outgoing controller is held");
  Require(SDL_DetachVirtualJoystick(ps), "detach outgoing virtual pad");
  const auto at_b = Interleave(driver, Device(SDL_EVENT_GAMEPAD_REMOVED, ps),
                               Device(SDL_EVENT_GAMEPAD_ADDED, next));
  std::printf("  controllers visible to newer consumer=%zu\n", at_b.size());
  Check(at_b.size() == 2 && at_b.front().id == survivor_id,
        "removal precedes the replacement add in the newer consumer");
  const auto after = Enumerate(driver);
  Check(after.size() == 2 && after.front().id == survivor_id &&
        after.back().id != original.front().id && after.back().id != survivor_id,
        "survivor keeps identity and replacement gets a fresh ID");
  driver.HandleEvent(Button(ps, true));  // stale reports for the removed instance are ignored
  state = State(input, 0);
  Check(state.gamepad.buttons == 0 && state.gamepad.thumb_lx == 0 &&
        State(input, 1).gamepad.thumb_lx == 15000,
        "replacement reuses player 0 neutral, survivor stays on player 1");
  Check(EffectivePrompt() == "playstation",
        "disconnect and Xbox replacement preserve the published launch prompt");

  Require(_putenv_s("R3HD_NONINTRUSIVE", "") == 0, "use real SDL identity snapshot");
  Require(SDL_GetGamepadTypeForID(next) == SDL_GAMEPAD_TYPE_XBOX360, "virtual Xbox type");
  PublishLaunchStyle();
  Check(EffectivePrompt() == "xbox",
        "new Auto launch with Xbox virtual pads publishes Xbox");
  Preference("playstation");
  Check(r3hd_prompts::RuntimeLaunchStyle() == Style::PlayStation, "manual PlayStation overrides Xbox");

  driver.HandleEvent(Device(SDL_EVENT_GAMEPAD_REMOVED, second));
  driver.HandleEvent(Device(SDL_EVENT_GAMEPAD_REMOVED, next));
  Require(Enumerate(driver).empty(), "driver closes remaining virtual handles");
  Require(SDL_DetachVirtualJoystick(second) && SDL_DetachVirtualJoystick(next), "detach remaining virtual pads");
  SDL_Quit();
  std::printf("G6P152_SDL_ORDER %s %d/%d\n", failures ? "FAIL" : "PASS", checks - failures, checks);
  return failures ? 1 : 0;
}
