// G6-P295 host test of tools/m2_host/r3hd_subtitle_size.h: larger subtitles. No game.
#include <cmath>
#include <cstdio>

#include "m2_host/r3hd_subtitle_size.h"

static int checks = 0, failures = 0;
static void Check(bool ok, const char* what) {
  ++checks;
  if (!ok) {
    ++failures;
    std::printf("FAIL %s\n", what);
  }
}

int main() {
  using namespace r3hd_subsize;
  Check(Parse(nullptr) == 1.0f && Parse("") == 1.0f && Parse("original") == 1.0f && Parse("200") == 1.0f, "anything else is the title's own size");
  Check(Parse("large") == 1.25f && Parse("larger") == 1.5f, "the two values");
  Check(Fit(1.5f, 0.4f) == 1.5f && std::fabs(Fit(1.5f, 0.7f) * 0.7f - kFill) < 1e-5f, "as large as asked for, or as large as fits");
  Check(Fit(1.5f, 0.97f) == 1.0f && Fit(1.25f, 1.4f) == 1.0f, "a text that is too wide already is never made smaller");
  Check(Fit(1.0f, 0.4f) == 1.0f && Fit(1.5f, 0.0f) == 1.0f && Fit(1.5f, NAN) == 1.0f && Fit(1.5f, 1e9f) == 1.0f, "nothing measured: nothing changed");
  Check(Codes("\\jc\\z140:Hello\\lyou", 1.25f) == "\\jc\\z175:Hello\\lyou", "the movies' size code");
  Check(Codes("\\w80:a\\h100:b\\c1:c\\s90:d", 1.5f) == "\\w120:a\\h150:b\\c1:c\\s90:d", "width and height, no other code");
  Check(Codes("\\\\z140:", 1.5f) == "\\\\z140:" && Codes("\\z:", 2) == "\\z:" && Codes("\\z140", 2) == "\\z140" && Codes("a\\", 2) == "a\\" && Codes("z140:", 2) == "z140:" &&
            Codes("\\z12345:", 2) == "\\z12345:", "what is no complete code stays");
  Box b = Grow({0.1f, 0.7f, 0.9f, 0.98f}, 0.5f, 0.05f, 0.05f);
  Check(b.left == 0.1f && b.right == 0.9f && std::fabs(b.top - 0.65f) < 1e-6f && b.bottom == 0.98f, "a narrow text: the box only grows upwards");
  b = Grow({0.1f, 0.7f, 0.9f, 0.98f}, 0.94f, 0.9f, 0.9f);
  Check(std::fabs(b.left + 0.0471429f) < 1e-6f && std::fabs(b.right - 1.0471429f) < 1e-6f && b.top == 0.0f, "a wide one: to both sides, the faded part outside");
  b = Grow({0.1f, 0.7f, 0.9f, 0.98f}, 0.77f, 0.0f, 0.0f);
  Check(std::fabs(b.left - 0.05f) < 1e-6f && std::fabs(b.right - 0.95f) < 1e-6f, "the dark part reaches the text's ends");
  b = Grow({0.05f, 0.79f, 0.95f, 1.0f}, 3.0f, 0.0f, 0.0f);
  Check(b.left == -kOutside && b.right == 1.0f + kOutside && b.top == 0.79f, "limits");
  b = Grow({0.1f, 0.7f, 0.9f, 0.9f}, 0.5f, 0.05f, 0.02f);
  Check(std::fabs(b.top - 0.68f) < 1e-6f && std::fabs(b.bottom - 0.93f) < 1e-6f, "the box follows the text both ways");
  b = Grow({0.1f, 0.7f, 0.9f, 0.98f}, 0.5f, 0.05f, 0.0f);
  Check(b.top == 0.7f && b.bottom == 1.0f, "but not past the screen's end");
  Check(Rows("one row") == 1 && Rows("\\jc\\z140:two\\lrows") == 2 && Rows("a \\\\l") == 1 && Rows("") == 1, "only \\l starts a row");
  Check(std::fabs(Lift(0.02f, 0.02f, 1) - 0.01f) < 1e-6f && std::fabs(Lift(0.04f, 0.04f, 2) - 0.03f) < 1e-6f, "all of it upwards: the last row stays");
  Check(std::fabs(Lift(0.02f, 0, 1) + 0.01f) < 1e-6f && std::fabs(Lift(0.04f, 0, 2) + 0.01f) < 1e-6f, "all of it downwards: the first row's top stays");
  Check(Rise(0.87f, 0.04f, 0.02f, 1) == 0.0f && std::fabs(Rise(0.92f, 0.04f, 0.02f, 1) - 0.01f) < 1e-6f && Rise(1.0f, 0.04f, 0.02f, 1) == 0.02f,
        "downwards while there is room, the rest upwards");
  Check(SlotOf(0) == kSlots && SlotOf(3) == kSlots + 120 && !SlotOf(200) && !SlotOf(0xFFFFFFFFu), "the voices' slot, or none");
  Scale s = ScaleOf(1280, 720);
  Check(s.x == 0.8f && s.y == 0.8f, "the letters' shape on 16:9");
  s = ScaleOf(640, 480);
  Check(s.x == 0.8f && s.y == 0.75f, "on 4:3");
  s = ScaleOf(1680, 720);
  Check(std::fabs(s.x - 0.7619048f) < 1e-6f && s.y == 0.8f, "on 21:9");
  std::printf("R3HD_SUBTITLE_SIZE_TEST %s %d checks, %d failures\n", failures ? "FAIL" : "PASS", checks, failures);
  return failures ? 1 : 0;
}
