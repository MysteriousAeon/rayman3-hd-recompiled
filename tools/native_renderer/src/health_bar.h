// The frames of the two health bars (Rayman's and that of a boss) fit together.
//
// The title builds a frame from pieces of one 512x512 texture: a cap with the wooden board and a short piece of the two
// rails, a middle that is stretched, and the round end. In the texture the rails of the cap are not at the height of the
// others (Rayman: 1.4 texels too high, boss: 0.55 too low) and a little thicker, so there was a step in both rails. Now the
// cap ends right behind its rivets, the middle begins there, and the cap is moved to the height of the middle. The
// red or yellow filling also stopped two texels before the end of its round tip, with a gap to the frame.
//
// For this only vertices are changed. The pieces are recognized by their texture coordinates, a table in the title's data
// at 0x82838B28.
//
// The rails are also thin: a bright line of 2.6 texels, which is less than two pixels in 720p, and a shadow below it. The
// upper one looked thinner still, because the filling covers its shadow. ThickenRails makes them 1.5 times as thick in the
// texture before it goes to the graphics card, with the round end and the cap. Pictures of mods stay as they are.
#pragma once

#include <algorithm>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <vector>

namespace r3plume {

struct HudVertex {  // as in the title's buffer: 36 bytes
  float x, y, z, w;
  unsigned color;
  float u, v;
  float unused[2];
};
static_assert(sizeof(HudVertex) == 36);

namespace health_bar {
constexpr float kTexel = 1.0f / 512.0f;
constexpr float kCapLeft = 200, kCapRight = 282, kCapCut = 247;  // columns of the texture; the cut is behind the rivets
constexpr float kMiddleLeft = 202, kMiddleRight = 214;
constexpr float kTipLeft = 132, kTipRight = 152, kTipEnd = 154;
constexpr float kTipReach = 155;  // where the end of the tip is drawn, so that it touches the frame
struct Frame {
  float capLow, capHigh, middleLow;  // rows of the texture, which is upside down
  float shift;  // rows from the rails of the middle to those of the cap
};
constexpr Frame kFrames[2] = {{80, 150, 4, 1.4f}, {350, 412, 274, -0.55f}};  // Rayman, boss

inline bool Is(float coordinate, float texel) { return std::abs(coordinate - texel * kTexel) < 0.2f * kTexel; }

// The two sides of a quad: true if its four corners have only these two columns and `low` as the lowest row.
inline bool Piece(const HudVertex* q, float left, float right, float low) {
  int lefts = 0, lows = 0;
  for (int i = 0; i < 4; ++i) {
    if (Is(q[i].u, left)) ++lefts;
    else if (!Is(q[i].u, right)) return false;
    lows += Is(q[i].v, low);
  }
  return lefts == 2 && lows == 2;
}
}  // namespace health_bar

// `count` vertices of one draw, four per quad. True if something was changed.
inline bool FixHealthBar(HudVertex* v, size_t count) {
  using namespace health_bar;
  bool changed = false;
  for (size_t i = 0; i + 4 <= count; i += 4) {
    HudVertex* q = v + i;
    // The round tip of the filling, rows 6-38 (red) or 266-298 (yellow).
    if (Piece(q, kTipLeft, kTipRight, 6) || Piece(q, kTipLeft, kTipRight, 266)) {
      float left = 0, right = 0;
      for (int k = 0; k < 4; ++k) (Is(q[k].u, kTipLeft) ? left : right) = q[k].x;
      for (int k = 0; k < 4; ++k) {
        if (!Is(q[k].u, kTipRight)) continue;
        q[k].x = left + (right - left) * (kTipReach - kTipLeft) / (kTipRight - kTipLeft);
        q[k].u = kTipEnd * kTexel;
      }
      changed = true;
      continue;
    }
    for (const Frame& f : kFrames) {
      if (!Piece(q, kCapLeft, kCapRight, f.capLow)) continue;
      float left = 0, right = 0;
      for (int k = 0; k < 4; ++k) (Is(q[k].u, kCapLeft) ? left : right) = q[k].x;
      const float cut = left + (right - left) * (kCapCut - kCapLeft) / (kCapRight - kCapLeft);
      bool joined = false;
      for (size_t j = 0; j + 4 <= count; j += 4) {  // the middle that begins where the cap ended
        HudVertex* m = v + j;
        if (!Piece(m, kMiddleLeft, kMiddleRight, f.middleLow)) continue;
        for (int k = 0; k < 4; ++k) {
          if (std::abs(m[k].x - right) > 1e-4f) continue;
          m[k].x = cut;
          joined = true;
        }
      }
      if (!joined) break;  // built in another way: leave it alone
      for (int k = 0; k < 4; ++k) {
        if (Is(q[k].u, kCapRight)) {
          q[k].x = cut;
          q[k].u = kCapCut * kTexel;
        }
        q[k].v += f.shift * kTexel;
      }
      changed = true;
      break;
    }
  }
  return changed;
}

namespace health_bar {
// The rails around the axis of a piece: rows (relative to the piece) and distances to the axis in texels.
struct Rails {
  int left, right, first, rows;  // columns and rows that belong to the piece
  float axis, inner, outer;  // as in the title's texture
  float newAxis;
  float round;  // column of the center of the round end, or 0
};
constexpr float kInner = 15.5f, kOuter = 22.9f;  // the new rails, the same for all pieces so that they fit together
constexpr float kFade = 8.0f;  // from there on everything is in its old place again
// Per bar: middle with the round end, cap. The new axis of the cap is that of the middle plus Frame::shift.
constexpr Rails kRails[2][2] = {
    {{176, 512, 4, 70, 36.95f, 15.5f, 20.45f, 36.95f, 455.5f}, {220, 284, 80, 70, 38.1f, 14.95f, 21.0f, 38.35f, 0}},
    {{168, 512, 274, 62, 29.97f, 15.45f, 20.47f, 29.97f, 475.5f}, {220, 284, 350, 62, 29.1f, 14.95f, 20.95f, 29.42f, 0}},
};

// Whether the middle of a bar is here: two bright lines at the right rows and almost nothing between them.
inline bool HasRails(const uint8_t* rgba, const Rails& r) {
  const auto texel = [&](float row) { return rgba + (size_t(r.first + int(row)) * 512 + 208) * 4; };
  const auto bright = [&](float row) { const uint8_t* t = texel(row); return t[3] > 230 && t[0] > 180 && t[1] > 180 && t[2] > 180; };
  const auto faint = [&](float row) { return texel(row)[3] < 90; };
  return bright(r.axis - 17.0f) && bright(r.axis + 18.6f) && faint(r.axis) && faint(r.axis - 12) && faint(r.axis + 12) &&
         faint(r.axis - 24) && faint(r.axis + 24);
}
}  // namespace health_bar

// `rgba`: level 0 of a texture with 512x512 texels. False if it is not the one with the health bars.
inline bool ThickenRails(std::vector<uint8_t>& rgba) {
  using namespace health_bar;
  if (rgba.size() < 512 * 512 * 4) return false;
  bool changed = false;
  std::vector<uint8_t> old;
  for (const auto& bar : kRails) {
    if (!HasRails(rgba.data(), bar[0])) continue;
    if (old.empty()) old = rgba;
    for (const Rails& r : bar) {
      for (int y = r.first; y < r.first + r.rows; ++y) {
        for (int x = r.left; x < r.right; ++x) {
          // The way from the axis to this texel, and how far it was along this way before.
          const float dy = float(y - r.first) - r.newAxis;
          const float dx = r.round > 0 && float(x) > r.round ? float(x) - r.round : 0.0f;
          const float d = std::sqrt(dx * dx + dy * dy);
          float from = d;
          if (d < kInner) from = d * r.inner / kInner;
          else if (d < kOuter) from = r.inner + (d - kInner) * (r.outer - r.inner) / (kOuter - kInner);
          else if (d < kOuter + kFade) from = r.outer + (d - kOuter) * (kOuter + kFade - r.outer) / kFade;
          const float scale = d > 0 ? from / d : 0.0f;
          const float axis = d < kOuter + kFade ? r.axis : r.newAxis;
          const float sx = float(x) - dx + dx * scale, sy = float(r.first) + axis + dy * scale;
          // Bilinear, colors weighted with their alpha.
          const int x0 = std::clamp(int(std::floor(sx)), 0, 510), y0 = std::clamp(int(std::floor(sy)), 0, 510);
          const float fx = std::clamp(sx - float(x0), 0.0f, 1.0f), fy = std::clamp(sy - float(y0), 0.0f, 1.0f);
          float color[3] = {}, alpha = 0;
          for (int k = 0; k < 4; ++k) {
            const uint8_t* t = &old[(size_t(y0 + (k >> 1)) * 512 + size_t(x0 + (k & 1))) * 4];
            const float w = ((k & 1) ? fx : 1 - fx) * ((k >> 1) ? fy : 1 - fy) * float(t[3]);
            alpha += w;
            for (int c = 0; c < 3; ++c) color[c] += w * float(t[c]);
          }
          uint8_t* out = &rgba[(size_t(y) * 512 + size_t(x)) * 4];
          if (alpha > 0.5f)
            for (int c = 0; c < 3; ++c) out[c] = uint8_t(color[c] / alpha + 0.5f);
          out[3] = uint8_t(alpha + 0.5f);
        }
      }
    }
    changed = true;
  }
  return changed;
}

}  // namespace r3plume
