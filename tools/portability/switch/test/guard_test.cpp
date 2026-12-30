// When does a start count as failed (start_guard.h)? The lines are those of the first two runs on a console (E-841).
#include <cstdio>
#include "../app/start_guard.h"
static int failed;
static void Is(bool ok, const char* what) { printf("%s %s\n", ok ? "ok  " : "FAIL", what); failed += !ok; }
int main() {
  const std::string start = "[info] [core] Switch: handheld mode, in focus\nVulkan instance API version 1.4.354\n", picture = "M15 present guest_output=1280x720\n",
                    crash = "==== std::terminate: filesystem error ====\n", away = "Switch: handheld mode, out of focus\n", back = "Switch: in focus\n",
                    end = "Switch: exiting process (0)\n", played = "R3HD played for three minutes\n";
  auto next = [](const std::string& before, const std::string& report, int64_t now) { return R3hdStartGuard(before, report, "7", now); };
  const auto one = next("0 0 0 7", start + picture, 1000), two = next(one.next, start + picture + crash, 1400), three = next(two.next, start + picture + end, 1500);
  Is(!one.basic && one.next == "1 0 1000 7", "the console went down after the first picture: one failure");
  Is(two.basic && two.next == "2 1 1400 7", "the second crash: the next start is a basic one");
  Is(three.basic, "a basic start says nothing about the person's settings");
  Is(next("1 0 900 7", start + picture + end, 1000).next == "0 0 900 7", "an orderly end clears the count");
  Is(next("1 0 900 7", start + picture + played + crash, 1000).next == "0 0 900 7", "so do three minutes of play");
  Is(next("0 0 0 7", start + picture + away, 1000).next == "0 0 0 7", "HOME and close is no failure");
  Is(next("0 0 0 7", start + picture + away + back, 1000).next == "1 0 1000 7", "back in front and then gone is one");
  Is(next("0 0 0 7", start, 1000).next == "1 0 1000 7", "no picture is one, as before");
  Is(next("0 0 0 7", "", 1000).next == "0 0 0 7", "the very first start is none");
  Is(!next("2 1 1000 7", "", 1000 + 25 * 3600).basic, "after a day the count starts again");
  return failed != 0;
}
