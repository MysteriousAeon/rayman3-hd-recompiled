// G6-P321: Deterministic 5.1->stereo and 5.1 passthrough channel-routing regression test.
// Verifies ITU-R BS.775 stereo downmix preserves center-channel dialogue (FC) and rear positional effects (BL/BR)
// without discarding surround channels or forcing mono, and verifies 6-channel desktop passthrough order.
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <vector>

#include <rex/platform.h>
#ifdef R3HD_FORCE_SCALAR_AUDIO
#undef REX_ARCH_AMD64
#define REX_ARCH_AMD64 0
#endif
#include <rex/audio/conversion.h>

namespace {

int g_checks = 0;
int g_failures = 0;

void Check(bool ok, const char* what) {
  ++g_checks;
  if (!ok) {
    ++g_failures;
    std::printf("FAIL %s\n", what);
  }
}

bool Near(float a, float b, float eps = 1e-5f) { return std::fabs(a - b) <= eps; }

float ToBE(float v) {
  uint32_t u = 0;
  std::memcpy(&u, &v, 4);
  u = rex::byte_swap(u);
  float out = 0.0f;
  std::memcpy(&out, &u, 4);
  return out;
}

// Builds a 6-channel sequential big-endian XAudio2 frame (FL, FR, FC, LFE, BL, BR).
std::vector<float> MakeFrame(size_t samples, float fl, float fr, float fc, float lfe, float bl, float br) {
  std::vector<float> buf(samples * 6, 0.0f);
  const float ch[6] = {fl, fr, fc, lfe, bl, br};
  for (size_t c = 0; c < 6; ++c) {
    const float be = ToBE(ch[c]);
    for (size_t i = 0; i < samples; ++i) buf[c * samples + i] = be;
  }
  return buf;
}

}  // namespace

int main() {
  using namespace rex::audio;
  constexpr size_t kN = 16;
  const StereoFold fold{};  // ITU-R BS.775: center=0.7071, surround=0.7071, lfe=0.0, scale=0.5858
  const float s = fold.scale;
  std::vector<float> out2(kN * 2, 0.0f);
  std::vector<float> out6(kN * 6, 0.0f);

  // 1. Center dialogue (FC): must land equally on BOTH L and R at -3 dB * scale (never lost!).
  {
    auto in = MakeFrame(kN, 0.0f, 0.0f, 0.8f, 0.0f, 0.0f, 0.0f);
    conversion::sequential_6_BE_to_interleaved_2_LE(out2.data(), in.data(), kN, fold, 1.0f);
    const float want = 0.8f * fold.center * s;
    Check(Near(out2[0], want) && Near(out2[1], want) && want > 0.3f, "FC center dialogue lands equally on L and R");
  }

  // 2. Front-left (FL) and Front-right (FR): full stereo separation.
  {
    auto in_l = MakeFrame(kN, 0.6f, 0.0f, 0.0f, 0.0f, 0.0f, 0.0f);
    conversion::sequential_6_BE_to_interleaved_2_LE(out2.data(), in_l.data(), kN, fold, 1.0f);
    Check(Near(out2[0], 0.6f * s) && Near(out2[1], 0.0f), "FL lands on L only");

    auto in_r = MakeFrame(kN, 0.0f, 0.6f, 0.0f, 0.0f, 0.0f, 0.0f);
    conversion::sequential_6_BE_to_interleaved_2_LE(out2.data(), in_r.data(), kN, fold, 1.0f);
    Check(Near(out2[0], 0.0f) && Near(out2[1], 0.6f * s), "FR lands on R only");
  }

  // 3. Rear-left (BL) and Rear-right (BR): positional audio preserved on their respective sides (never lost!).
  {
    auto in_bl = MakeFrame(kN, 0.0f, 0.0f, 0.0f, 0.0f, 0.9f, 0.0f);
    conversion::sequential_6_BE_to_interleaved_2_LE(out2.data(), in_bl.data(), kN, fold, 1.0f);
    Check(Near(out2[0], 0.9f * fold.surround * s) && Near(out2[1], 0.0f), "BL rear-left preserved on L only");

    auto in_br = MakeFrame(kN, 0.0f, 0.0f, 0.0f, 0.0f, 0.0f, 0.9f);
    conversion::sequential_6_BE_to_interleaved_2_LE(out2.data(), in_br.data(), kN, fold, 1.0f);
    Check(Near(out2[0], 0.0f) && Near(out2[1], 0.9f * fold.surround * s), "BR rear-right preserved on R only");
  }

  // 4. Combined 5.1 mix: L != R (not forced to mono), all active channels present, clamped to [-1, 1].
  {
    auto in = MakeFrame(kN, 0.5f, 0.1f, 0.4f, 0.9f, 0.3f, 0.0f);
    conversion::sequential_6_BE_to_interleaved_2_LE(out2.data(), in.data(), kN, fold, 1.0f);
    const float want_l = (0.5f + 0.4f * fold.center + 0.3f * fold.surround) * s;
    const float want_r = (0.1f + 0.4f * fold.center) * s;
    Check(Near(out2[0], want_l) && Near(out2[1], want_r) && out2[0] > out2[1] + 0.2f,
          "Combined 5.1->stereo preserves spatial stereo balance and drops LFE per BS.775");
  }

  // 5. Desktop 6-channel passthrough: preserves all 6 channels in exact XAudio2 order (FL, FR, FC, LFE, BL, BR).
  {
    auto in = MakeFrame(kN, 0.1f, 0.2f, 0.3f, 0.4f, 0.5f, 0.6f);
    conversion::sequential_6_BE_to_interleaved_6_LE(out6.data(), in.data(), kN, SurroundMix{}, 1.0f);
    Check(Near(out6[0], 0.1f) && Near(out6[1], 0.2f) && Near(out6[2], 0.3f) &&
              Near(out6[3], 0.4f) && Near(out6[4], 0.5f) && Near(out6[5], 0.6f),
          "Desktop 6ch passthrough preserves FL, FR, FC, LFE, BL, BR order");
  }

  std::printf("G6P321_ANDROID_AUDIO_TEST checks=%d failures=%d\n", g_checks, g_failures);
  return g_failures ? 1 : 0;
}
