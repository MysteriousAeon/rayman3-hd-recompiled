// Basic graphics after two starts in a row that failed (D-510; D-545): no picture, or a picture and then an end within three minutes while the
// program was in front, without the words of an orderly end. The first console crashed after its first picture, and that did not count (E-841).
// Someone who presses HOME and closes the program has made no failure.
// start_guard.txt beside the program goes from start to start: failures, whether the last start was a basic one, the time of the last
// failure, a word for the graphics settings. Deleting it starts the count again.
#pragma once
#include <cstdint>
#include <cstdio>
#include <string>

struct R3hdStartGuard {
  static constexpr const char* kAsked = "Vulkan instance API version";   // lines of the runtime's log
  static constexpr const char* kPicture = "M15 present guest_output";
  static constexpr const char* kEnded = "Switch: exiting process";
  static constexpr const char* kPlayed = "R3HD played for three minutes";   // report_file.c
  bool basic = false;
  std::string next;

  static bool Failed(const std::string& report) {
    const auto has = [&](const char* text) { return report.find(text) != std::string::npos; };
    if (has(kEnded) || has(kPlayed)) return false;
    const size_t front = report.rfind("in focus"), away = report.rfind("out of focus");
    return !has(kPicture) || away == std::string::npos || (front != std::string::npos && front > away);
  }

  // before: the text of the last start; report: what the last start wrote; settings: a word without spaces
  R3hdStartGuard(const std::string& before, const std::string& report, const std::string& settings, int64_t now) {
    const bool asked = report.find(kAsked) != std::string::npos;
    int failures = 0, was_basic = 0;
    long long last = 0;
    char of[80] = "";
    if (std::sscanf(before.c_str(), "%d %d %lld %79s", &failures, &was_basic, &last, of) == 4 && settings == of) {
      if (!was_basic) {   // a basic start says nothing about the person's own settings
        if (asked && Failed(report)) ++failures, last = now;
        else if (asked) failures = 0;
      }
      if (now - last > 24 * 3600 || last > now) failures = 0;
    } else {
      failures = 0, last = 0;
    }
    basic = failures >= 2;
    next = std::to_string(failures) + (basic ? " 1 " : " 0 ") + std::to_string(last) + " " + settings;
  }
};
