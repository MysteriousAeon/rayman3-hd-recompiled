// G6-P245 (D-468) test: the generator's shaders (tools/g6p184_framegen_shaders_src.py) on made-up pictures, software device.
// Usage: g6p245_hud_mask_test SHADER.hlsl [WIDTH HEIGHT PICTURE.rgba]. With a picture: how fades come out, as a table (G6-P257).
// A world that moves 16 pixels to the side, a score box that does not, and a
// clear panel, and a thing that moves with the world and changes its colour like a spinning gem (G6-P246).
// No window, no game data. Prints the measurements and every failure; exit 0 without one.
#define NOMINMAX
#include <d3d11.h>
#include <d3dcompiler.h>
#include <windows.h>
#include <wrl/client.h>

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <iterator>
#include <map>
#include <string>
#include <vector>
using Microsoft::WRL::ComPtr;
using Picture = std::vector<uint32_t>;
struct Constants { UINT fw, fh, dw, dh, sw, sh, radius, prior, mode; float cut, hud, scale; };
struct Texture { ComPtr<ID3D11Texture2D> t; ComPtr<ID3D11ShaderResourceView> s; ComPtr<ID3D11UnorderedAccessView> u; };
static UINT W = 384, H = 224;
static ComPtr<ID3D11Device> device;
static ComPtr<ID3D11DeviceContext> context;
static int failures = 0;
#define CHECK(c) do { if (!(c)) { ++failures; std::printf("FAIL line %d: %s\n", __LINE__, #c); } } while (0)

static void Must(HRESULT hr, const char* what) {
  if (FAILED(hr)) { std::printf("FAIL %s %08lX\n", what, static_cast<unsigned long>(hr)); std::exit(1); }
}
static Texture Make(UINT w, UINT h, DXGI_FORMAT format) {
  Texture r;
  D3D11_TEXTURE2D_DESC d{w, h, 1, 1, format, {1, 0}, D3D11_USAGE_DEFAULT, D3D11_BIND_SHADER_RESOURCE | D3D11_BIND_UNORDERED_ACCESS, 0, 0};
  Must(device->CreateTexture2D(&d, nullptr, &r.t), "texture");
  Must(device->CreateShaderResourceView(r.t.Get(), nullptr, &r.s), "view");
  Must(device->CreateUnorderedAccessView(r.t.Get(), nullptr, &r.u), "storage view");
  return r;
}

// a score box: two-pixel lines and strokes, the world between them
static bool InBox(UINT x, UINT y) {
  if (x < 160 || x >= 256 || y < 80 || y >= 112) return false;
  const UINT u = x - 160, v = y - 80;
  return u < 2 || u >= 94 || v < 2 || v >= 30 || (v >= 8 && v < 24 && (u % 12 < 2 || (u % 24 < 12 && v % 7 < 2)));
}
// the flashing thing; x without the world's movement
static bool InThing(double x, UINT y) { return x >= 280 && x < 304 && y >= 40 && y < 72; }
static bool InPanel(UINT x, UINT y) { return x >= 24 && x < 136 && y >= 128 && y < 200; }
// `shift`: how far the world has moved. `known`: is the HUD in alpha, or 1 everywhere as in a movie?
static Picture Draw(double shift, bool known) {
  Picture p(size_t(W) * H);
  for (UINT y = 0; y < H; ++y)
    for (UINT x = 0; x < W; ++x) {
      const double u = x - shift, v = y;
      double c = 0.45 + 0.17 * std::sin(u * 0.21 + v * 0.07) + 0.14 * std::sin(u * 0.083 - v * 0.19) + 0.1 * std::sin(v * 0.31 + u * 0.037);
      double r = c * 0.5, g = c, b = c * 0.6;
      uint32_t a = 0;
      if (InThing(u, y)) { r = 0.55 + shift * 0.025; g = 0.95 - shift * 0.015; b = 1; }
      if (InPanel(x, y)) { r = r * 0.7 + 0.3; g *= 0.7; b *= 0.7; a = 1; }
      if (InBox(x, y)) { r = 1; g = 0; b = 1; a = 3; }
      auto q = [](double f) { return static_cast<uint32_t>(std::lround(std::clamp(f, 0.0, 1.0) * 1023)); };
      p[size_t(y) * W + x] = q(r) | q(g) << 10 | q(b) << 20 | (known ? a : 3u) << 30;
    }
  return p;
}
static int Apart(uint32_t a, uint32_t b) {
  int m = 0;
  for (int s : {0, 10, 20}) m = std::max(m, std::abs(int(a >> s & 1023) - int(b >> s & 1023)));
  return m;
}

int main(int argc, char** argv) {
  if (argc != 2 && argc != 5) return 2;
  if (argc == 5) { W = std::strtoul(argv[2], nullptr, 10); H = std::strtoul(argv[3], nullptr, 10); }
  std::ifstream file(argv[1], std::ios::binary);
  const std::string source{std::istreambuf_iterator<char>(file), std::istreambuf_iterator<char>()};
  Must(D3D11CreateDevice(nullptr, D3D_DRIVER_TYPE_WARP, nullptr, 0, nullptr, 0, D3D11_SDK_VERSION, &device, nullptr, &context), "software device");
  std::map<std::string, ComPtr<ID3D11ComputeShader>> shaders;
  for (const char* entry : {"LumaDownsampleInitCS", "LumaDownsample2xCS", "BlockMatchCS", "FlowSmoothCS", "SynthesizeMidpointCS"}) {
    ComPtr<ID3DBlob> code, errors;
    const HRESULT hr = D3DCompile(source.data(), source.size(), "generator", nullptr, nullptr, entry, "cs_5_0", D3DCOMPILE_OPTIMIZATION_LEVEL3, 0, &code, &errors);
    if (FAILED(hr)) { std::printf("FAIL %s: %s\n", entry, errors ? static_cast<const char*>(errors->GetBufferPointer()) : "?"); return 1; }
    Must(device->CreateComputeShader(code->GetBufferPointer(), code->GetBufferSize(), nullptr, &shaders[entry]), entry);
  }
  // the sizes and passes of g6p182_framegen.h below 2560 pixels of width
  const UINT w[3] = {W / 2, W / 4, W / 8}, h[3] = {H / 2, H / 4, H / 8};
  const auto kLuma = DXGI_FORMAT_R8_UNORM, kFlow = DXGI_FORMAT_R16G16_FLOAT, kColour = DXGI_FORMAT_R10G10B10A2_UNORM;
  Texture first = Make(W, H, kColour), second = Make(W, H, kColour), out = Make(W, H, kColour), l0[3], l1[3], fwd[3], back[3];
  for (int i = 0; i < 3; ++i) {
    l0[i] = Make(w[i], h[i], kLuma); l1[i] = Make(w[i], h[i], kLuma);
    fwd[i] = Make((w[i] + 1) / 2, (h[i] + 1) / 2, kFlow); back[i] = Make((w[i] + 1) / 2, (h[i] + 1) / 2, kFlow);
  }
  Texture smooth_fwd = Make((w[0] + 1) / 2, (h[0] + 1) / 2, kFlow), smooth_back = Make((w[0] + 1) / 2, (h[0] + 1) / 2, kFlow);
  ComPtr<ID3D11Buffer> stats[2], constants;
  ComPtr<ID3D11ShaderResourceView> stats_view[2];
  ComPtr<ID3D11UnorderedAccessView> stats_out[2];
  for (int i = 0; i < 2; ++i) {
    D3D11_BUFFER_DESC d{64, D3D11_USAGE_DEFAULT, D3D11_BIND_SHADER_RESOURCE | D3D11_BIND_UNORDERED_ACCESS, 0, D3D11_RESOURCE_MISC_BUFFER_STRUCTURED, 4};
    Must(device->CreateBuffer(&d, nullptr, &stats[i]), "buffer");
    Must(device->CreateShaderResourceView(stats[i].Get(), nullptr, &stats_view[i]), "buffer view");
    Must(device->CreateUnorderedAccessView(stats[i].Get(), nullptr, &stats_out[i]), "buffer storage view");
  }
  D3D11_BUFFER_DESC cd{48, D3D11_USAGE_DEFAULT, D3D11_BIND_CONSTANT_BUFFER, 0, 0, 0};
  Must(device->CreateBuffer(&cd, nullptr, &constants), "constants");
  ComPtr<ID3D11SamplerState> sampler;
  D3D11_SAMPLER_DESC sd{};
  sd.Filter = D3D11_FILTER_MIN_MAG_MIP_LINEAR;
  sd.AddressU = sd.AddressV = sd.AddressW = D3D11_TEXTURE_ADDRESS_CLAMP;
  sd.MaxLOD = D3D11_FLOAT32_MAX;
  Must(device->CreateSamplerState(&sd, &sampler), "sampler");
  ComPtr<ID3D11Texture2D> staging;
  D3D11_TEXTURE2D_DESC rd{W, H, 1, 1, kColour, {1, 0}, D3D11_USAGE_STAGING, 0, D3D11_CPU_ACCESS_READ, 0};
  Must(device->CreateTexture2D(&rd, nullptr, &staging), "read back");

  auto generate = [&](const Picture& a, const Picture& b) {
    context->UpdateSubresource(first.t.Get(), 0, nullptr, a.data(), W * 4, 0);
    context->UpdateSubresource(second.t.Get(), 0, nullptr, b.data(), W * 4, 0);
    const UINT zero[4]{};
    for (auto& s : stats_out) context->ClearUnorderedAccessViewUint(s.Get(), zero);
    auto pass = [&](const char* entry, Constants k, UINT dw, UINT dh, std::vector<ID3D11ShaderResourceView*> in, std::vector<ID3D11UnorderedAccessView*> to) {
      k.dw = dw; k.dh = dh;
      context->UpdateSubresource(constants.Get(), 0, nullptr, &k, 0, 0);
      ID3D11ShaderResourceView* no_in[6]{}; ID3D11UnorderedAccessView* no_out[4]{};
      context->CSSetUnorderedAccessViews(0, 4, no_out, nullptr); context->CSSetShaderResources(0, 6, no_in);
      context->CSSetShader(shaders[entry].Get(), nullptr, 0);
      context->CSSetConstantBuffers(0, 1, constants.GetAddressOf()); context->CSSetSamplers(0, 1, sampler.GetAddressOf());
      context->CSSetUnorderedAccessViews(0, UINT(to.size()), to.data(), nullptr); context->CSSetShaderResources(0, UINT(in.size()), in.data());
      context->Dispatch((dw + 7) / 8, (dh + 7) / 8, 1);
    };
    auto fw = [&](int i) { return (w[i] + 1) / 2; }; auto fh = [&](int i) { return (h[i] + 1) / 2; };
    Constants k{W, H, 0, 0, W, H, 0, 0, 2, .175f, .015f, 2.f};
    pass("LumaDownsampleInitCS", k, w[0], h[0], {first.s.Get(), second.s.Get()}, {l0[0].u.Get(), l1[0].u.Get(), stats_out[0].Get()});
    for (int i = 1; i < 3; ++i) {
      k.sw = w[i - 1]; k.sh = h[i - 1];
      pass("LumaDownsample2xCS", k, w[i], h[i], {l0[i - 1].s.Get(), l1[i - 1].s.Get()}, {l0[i].u.Get(), l1[i].u.Get()});
    }
    for (int i = 2; i >= 0; --i) {
      k.sw = w[i]; k.sh = h[i]; k.radius = i == 2 ? 4 : 2; k.prior = i != 2;
      pass("BlockMatchCS", k, fw(i), fh(i), {l0[i].s.Get(), l1[i].s.Get(), i == 2 ? nullptr : fwd[i + 1].s.Get()}, {fwd[i].u.Get()});
      pass("BlockMatchCS", k, fw(i), fh(i), {l1[i].s.Get(), l0[i].s.Get(), i == 2 ? nullptr : back[i + 1].s.Get()}, {back[i].u.Get()});
    }
    pass("FlowSmoothCS", k, fw(0), fh(0), {nullptr, nullptr, fwd[0].s.Get()}, {smooth_fwd.u.Get()});
    pass("FlowSmoothCS", k, fw(0), fh(0), {nullptr, nullptr, back[0].s.Get()}, {smooth_back.u.Get()});
    pass("SynthesizeMidpointCS", k, W, H, {first.s.Get(), second.s.Get(), smooth_fwd.s.Get(), smooth_back.s.Get(), stats_view[0].Get()}, {out.u.Get(), stats_out[1].Get()});
    context->CopyResource(staging.Get(), out.t.Get());
    D3D11_MAPPED_SUBRESOURCE m;
    Must(context->Map(staging.Get(), 0, D3D11_MAP_READ, 0, &m), "map");
    Picture p(size_t(W) * H);
    for (UINT y = 0; y < H; ++y) std::copy_n(reinterpret_cast<const uint32_t*>(static_cast<const char*>(m.pData) + y * m.RowPitch), W, &p[size_t(y) * W]);
    context->Unmap(staging.Get(), 0);
    return p;
  };

  // Fades (G6-P257): the picture moves by `pan` pixels and goes to black (or white) by `step` between two real pictures.
  // Returns the error (dB, higher is better) of the generated picture, the newer real one, and the plain average.
  struct Fade { double made, held, mean; };
  auto fade = [&](auto&& colour, double pan, double step, bool white) {
    auto frame = [&](double t) {
      Picture p(size_t(W) * H);
      const double keep = 1 - 0.25 - step * t;  // t = 0, 0.5, 1: the middle of a fade
      for (UINT y = 0; y < H; ++y)
        for (UINT x = 0; x < W; ++x) {
          double c[3];
          colour(x - pan * t, y, c);
          uint32_t v = 0;
          for (int i = 0; i < 3; ++i) v |= uint32_t(std::lround(std::clamp(c[i] * keep + (white ? 1 - keep : 0), 0.0, 1.0) * 1023)) << (10 * i);
          p[size_t(y) * W + x] = v;
        }
      return p;
    };
    const Picture a = frame(0), truth = frame(0.5), b = frame(1), made = generate(a, b);
    double e[3]{}; size_t n = 0;
    for (UINT y = 16; y < H - 16; ++y)
      for (UINT x = 32; x < W - 32; ++x)
        for (int s : {0, 10, 20}) {
          const size_t i = size_t(y) * W + x;
          const double t = truth[i] >> s & 1023, m = made[i] >> s & 1023, u = a[i] >> s & 1023, v = b[i] >> s & 1023;
          e[0] += (m - t) * (m - t); e[1] += (v - t) * (v - t); e[2] += ((u + v) / 2 - t) * ((u + v) / 2 - t); ++n;
        }
    auto db = [&](double sum) { return 10 * std::log10(1023.0 * 1023.0 / std::max(sum / double(n), 0.05)); };
    return Fade{db(e[0]), db(e[1]), db(e[2])};
  };
  if (argc == 5) {
    std::ifstream raw(argv[4], std::ios::binary);
    const std::vector<char> px{std::istreambuf_iterator<char>(raw), std::istreambuf_iterator<char>()};
    if (px.size() != size_t(W) * H * 4) { std::printf("FAIL picture size\n"); return 1; }
    auto colour = [&](double x, double y, double* c) {  // between two pixels of the row
      const double u = std::clamp(x, 0.0, W - 1.001); const size_t i = size_t(u), r = size_t(y) * W; const double f = u - double(i);
      for (int k = 0; k < 3; ++k) c[k] = (uint8_t(px[(r + i) * 4 + k]) * (1 - f) + uint8_t(px[(r + i + 1) * 4 + k]) * f) / 255;
    };
    for (double pan : {0.0, 3.0, 12.0})
      for (bool white : {false, true})
        for (double step : {0.0, 1 / 60., 1 / 30., 1 / 15., 1 / 8., 1 / 4.}) {
          if (white && !step) continue;
          const Fade f = fade(colour, pan, step, white);
          std::printf("pan %4.1f %s step %.3f: made %5.1f dB, newer picture %5.1f, average %5.1f\n", pan, white ? "white" : "black", step, f.made, f.held, f.mean);
        }
    return 0;
  }

  struct Result { size_t box_wrong = 0, ghosts = 0, thing_wrong = 0; double world = 0, panel = 0, world_held = 0, panel_held = 0; };
  auto measure = [&](bool known) {
    const Picture a = Draw(0, known), truth = Draw(8, known), b = Draw(16, known), made = generate(a, b);
    Result r; size_t world = 0, panel = 0;
    for (UINT y = 0; y < H; ++y)
      for (UINT x = 24; x < W - 24; ++x) {
        const size_t i = size_t(y) * W + x;
        if (InBox(x, y)) { r.box_wrong += Apart(made[i], b[i]) > 4; continue; }  // 4 of 1023: the output is rounded
        const int red = int(made[i] & 1023), green = int(made[i] >> 10 & 1023), blue = int(made[i] >> 20 & 1023);
        if (x >= 270 && x < 330 && y >= 32 && y < 80) { r.thing_wrong += (blue > 700) != InThing(double(x) - 8, y); continue; }
        if (!InPanel(x, y) && red > green + 80) ++r.ghosts;                       // the world is never red
        if (InPanel(x, y)) { r.panel += Apart(made[i], truth[i]); r.panel_held += Apart(b[i], truth[i]); ++panel; }
        else { r.world += Apart(made[i], truth[i]); r.world_held += Apart(b[i], truth[i]); ++world; }
      }
    r.world /= double(world); r.world_held /= double(world); r.panel /= double(panel); r.panel_held /= double(panel);
    std::printf("%s: box pixels wrong %zu, HUD colour beside it %zu, flashing thing wrong %zu of 768, world %.1f (held picture %.1f), clear panel %.1f (held %.1f)\n",
                known ? "HUD known" : "not known", r.box_wrong, r.ghosts, r.thing_wrong, r.world, r.world_held, r.panel, r.panel_held);
    return r;
  };
  const Result known = measure(true), unknown = measure(false);
  CHECK(known.box_wrong == 0);                       // the HUD is the newer picture's
  CHECK(known.ghosts == 0);                          // and nothing of it lands on the world
  CHECK(known.world < known.world_held * 0.25);      // the world still moves
  CHECK(known.panel < known.panel_held * 0.5);       // behind a clear panel too
  CHECK(unknown.world < unknown.world_held * 0.25);  // 1 everywhere (movies): not taken for a HUD that stands still
  CHECK(unknown.box_wrong + unknown.ghosts > 0);     // the test's pictures do show the defect without the mask
  CHECK(known.thing_wrong < 40);                     // whole and in its place
  return failures != 0;
}
