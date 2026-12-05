"""Remove the SDL input driver's event watch before releasing its state."""

import argparse
from pathlib import Path
import re


SDK = Path(__file__).resolve().parents[1] / "external/rexglue-sdk"
DRIVER = Path("src/input/sdl/sdl_input_driver.cpp")
HEADER = Path("include/rex/input/sdl/sdl_input_driver.h")


def replace_once(text, before, after):
    if text.count(before) != 1:
        raise ValueError(f"unexpected SDL input layout near {before.splitlines()[0]}")
    return text.replace(before, after, 1)


def patch(driver, header):
    declaration = "  static bool SDLCALL WatchEvent(void* userdata, SDL_Event* event);"
    removal = "  SDL_RemoveEventWatch(&WatchEvent, this);"
    if removal in driver or declaration in header:
        if (driver.count(removal) == 1 and header.count(declaration) == 1
                and driver.count("RemoveEventWatch();") == 3
                and driver.count("event_watch_registered_ = SDL_AddEventWatch(&WatchEvent, this);") == 1):
            return driver, header
        raise ValueError("incomplete SDL watch patch")

    registration = re.search(
        r"(?m)^      SDL_AddEventWatch\(\n          \[\]\(void\* userdata, SDL_Event\* event\) -> bool \{\n"
        r"(?P<body>.*?)^          \},\n          this\);", driver, re.DOTALL,
    )
    if not registration or driver.count("SDL_AddEventWatch(") != 1:
        raise ValueError("unexpected SDL input watch registration")
    watch_body = "\n".join(line[10:] if line else "" for line in registration["body"].splitlines())
    driver = driver[:registration.start()] + (
        "      event_watch_registered_ = SDL_AddEventWatch(&WatchEvent, this);"
    ) + driver[registration.end():]
    driver = replace_once(driver, "SDLInputDriver::~SDLInputDriver() {}", f"""SDLInputDriver::~SDLInputDriver() {{
  RemoveEventWatch();
}}

bool SDLCALL SDLInputDriver::WatchEvent(void* userdata, SDL_Event* event) {{
{watch_body}
}}

void SDLInputDriver::RemoveEventWatch() {{
  if (!event_watch_registered_) return;
  // Pinned SDL dispatch and removal share the watch-list mutex. Call outside
  // the controller and queue locks, with the SDL events reference still live.
{removal}
  event_watch_registered_ = false;
}}""")
    driver = replace_once(driver, '    CloseMotorsLocked("title_exit");\n  }\n}',
                          '    CloseMotorsLocked("title_exit");\n  }\n  if (!window) RemoveEventWatch();\n}')
    driver = replace_once(driver, '    r3hd_ds::ReleaseAll(controllers_, "close");',
                          '    RemoveEventWatch();\n    r3hd_ds::ReleaseAll(controllers_, "close");')
    header = replace_once(header, "  void HandleEvent(const SDL_Event& event);",
                          f"{declaration}\n  void RemoveEventWatch();\n  void HandleEvent(const SDL_Event& event);")
    header = replace_once(header, "  bool sdl_events_initialized_;",
                          "  bool sdl_events_initialized_;\n  bool event_watch_registered_ = false;")
    return driver, header


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sdk", type=Path, default=SDK, help="override SDK root for a private source replay")
    args = parser.parse_args()
    paths = [args.sdk / DRIVER, args.sdk / HEADER]
    before = [path.read_text(encoding="utf-8") for path in paths]
    after = patch(*before)
    for path, old, new in zip(paths, before, after):
        if old != new:
            path.write_text(new, encoding="utf-8")
    print("G6P154_SDL_WATCH_PATCH", "already applied" if tuple(before) == after else "applied")


if __name__ == "__main__":
    main()
