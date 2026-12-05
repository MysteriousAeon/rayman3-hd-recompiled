"""Serialize the SDL pending-event swap with controller-state dispatch."""

import argparse
from pathlib import Path


DRIVER = (Path(__file__).resolve().parents[1] /
          "external/rexglue-sdk/src/input/sdl/sdl_input_driver.cpp")
BEFORE = """std::unique_lock<std::mutex> SDLInputDriver::DrainAndLock() {
  std::vector<SDL_Event> events;
  {
    std::lock_guard<std::mutex> guard(event_queue_mutex_);
    events.swap(pending_events_);
  }
  std::unique_lock<std::mutex> guard(controllers_mutex_);
  for (const auto& event : events) {
"""
AFTER = """std::unique_lock<std::mutex> SDLInputDriver::DrainAndLock() {
  // Serialize batch collection with dispatch so a later drain cannot overtake it.
  // The SDL event watch only takes the queue lock. Release it before SDL calls.
  std::unique_lock<std::mutex> guard(controllers_mutex_);
  std::vector<SDL_Event> events;
  {
    std::lock_guard<std::mutex> guard(event_queue_mutex_);
    events.swap(pending_events_);
  }
  for (const auto& event : events) {
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--driver", type=Path, default=DRIVER, help="override the driver source for offline A/B")
    path = parser.parse_args().driver
    text = path.read_text(encoding="utf-8")
    if text.count(AFTER) == 1 and BEFORE not in text:
        print(f"already patched {path}")
        return
    if text.count(BEFORE) != 1 or AFTER in text:
        raise SystemExit(f"unexpected SDL drain layout in {path}")
    path.write_text(text.replace(BEFORE, AFTER, 1), encoding="utf-8")
    print(f"patched {path}")


if __name__ == "__main__":
    main()
