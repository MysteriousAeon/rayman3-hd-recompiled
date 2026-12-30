// -(a * b - c) must be -0 when a * b == c: the console's fnmsub says so, and so does the written expression.
// A compiler may not turn it into c - a * b, which is +0. Exit 1 if this one does.
#include <cmath>
#include <cstdio>
__attribute__((noinline)) double Fnmsub(double a, double b, double c) { return -std::fma(a, b, -c); }
__attribute__((noinline)) float FnmsubF(float a, float b, float c) { return -std::fma(a, b, -c); }
int main() {
  double d = Fnmsub(2.0, 3.0, 6.0); float f = FnmsubF(2.0f, 3.0f, 6.0f);
  std::printf("fnmsub zero: double %s, float %s\n", std::signbit(d) ? "-0 right" : "+0 WRONG", std::signbit(f) ? "-0 right" : "+0 WRONG");
  return !std::signbit(d) || !std::signbit(f);
}
