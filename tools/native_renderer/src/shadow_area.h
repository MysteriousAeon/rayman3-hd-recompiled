// The part of the screen where the title's character shadows can be, so that the shadow pass does not run everywhere.
//
// The title has four slices of the view depth, each with its own box in light space (x and y from -1 to 1). A shadow falls
// on whatever is behind the characters in the direction of the light, so the box has no end there. This is the rectangle
// around its picture on the screen.
#pragma once

#include <algorithm>
#include <array>
#include <cmath>

namespace r3plume {

using Matrix4 = std::array<std::array<double, 4>, 4>;  // for row vectors: v * m

inline Matrix4 Multiply(const Matrix4& a, const Matrix4& b) {
  Matrix4 r{};
  for (int i = 0; i < 4; ++i)
    for (int j = 0; j < 4; ++j)
      for (int k = 0; k < 4; ++k) r[i][j] += a[i][k] * b[k][j];
  return r;
}

inline bool Invert(Matrix4 m, Matrix4& out) {
  out = {};
  for (int i = 0; i < 4; ++i) out[i][i] = 1.0;
  for (int c = 0; c < 4; ++c) {
    int p = c;
    for (int r = c + 1; r < 4; ++r)
      if (std::abs(m[r][c]) > std::abs(m[p][c])) p = r;
    if (!(std::abs(m[p][c]) > 1e-30)) return false;
    std::swap(m[p], m[c]);
    std::swap(out[p], out[c]);
    const double d = 1.0 / m[c][c];
    for (int j = 0; j < 4; ++j) m[c][j] *= d, out[c][j] *= d;
    for (int r = 0; r < 4; ++r) {
      if (r == c) continue;
      const double f = m[r][c];
      for (int j = 0; j < 4; ++j) m[r][j] -= f * m[c][j], out[r][j] -= f * out[c][j];
    }
  }
  return true;
}

struct ShadowArea {
  double x0 = 1, y0 = 1, x1 = -1, y1 = -1;  // -1 to 1, y up
  bool Empty() const { return x0 >= x1 || y0 >= y1; }
};

// `c`: constants of the title's shadow pass: inverse view (c0), inverse projection (c4), four matrices from the world to
// the light (c8). Bit n of `slices`: slice n has characters in its shadow map.
inline ShadowArea FindShadowArea(const float* c, unsigned slices) {
  const ShadowArea all{-1, -1, 1, 1};
  auto matrix = [&](int reg) {
    Matrix4 m;
    for (int i = 0; i < 4; ++i)
      for (int j = 0; j < 4; ++j) m[i][j] = c[(reg + j) * 4 + i];  // a register is a column
    return m;
  };
  const Matrix4 toWorld = Multiply(matrix(4), matrix(0));
  ShadowArea area;
  for (int s = 0; s < 4; ++s) {
    if (!(slices >> s & 1)) continue;
    Matrix4 toScreen;
    if (!Invert(Multiply(toWorld, matrix(8 + 4 * s)), toScreen)) return all;
    // Four edges of the box, from depth 0 to infinity in the direction of the light (last coordinate 0).
    double p[8][4];
    for (int i = 0; i < 8; ++i) {
      const double end = i & 4 ? 1.0 : 0.0;
      const double v[4] = {end ? 0.0 : (i & 1 ? 1.0 : -1.0), end ? 0.0 : (i & 2 ? 1.0 : -1.0), end, end ? 0.0 : 1.0};
      for (int j = 0; j < 4; ++j) {
        p[i][j] = 0;
        for (int k = 0; k < 4; ++k) p[i][j] += v[k] * toScreen[k][j];
        if (!std::isfinite(p[i][j])) return all;
      }
    }
    // Everything between these points; what is behind the camera (w <= 0) is cut off.
    constexpr double kNear = 1e-3;
    auto add = [&](double x, double y, double w) {
      area.x0 = std::min(area.x0, x / w), area.x1 = std::max(area.x1, x / w);
      area.y0 = std::min(area.y0, y / w), area.y1 = std::max(area.y1, y / w);
    };
    for (int i = 0; i < 8; ++i) {
      if (p[i][3] >= kNear) add(p[i][0], p[i][1], p[i][3]);
      for (int j = i + 1; j < 8; ++j) {
        if ((p[i][3] >= kNear) == (p[j][3] >= kNear)) continue;
        const double t = (kNear - p[i][3]) / (p[j][3] - p[i][3]);
        add(p[i][0] + (p[j][0] - p[i][0]) * t, p[i][1] + (p[j][1] - p[i][1]) * t, kNear);
      }
    }
  }
  area.x0 = std::max(area.x0, -1.0), area.y0 = std::max(area.y0, -1.0);
  area.x1 = std::min(area.x1, 1.0), area.y1 = std::min(area.y1, 1.0);
  return area;
}

}  // namespace r3plume
