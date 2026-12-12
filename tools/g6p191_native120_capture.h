// G6-P191: Strictly opt-in bounded consecutive backbuffer capture (max 8 readbacks per process).
// Completely inert unless R3HD_EXP_NATIVE_120_CAPTURE_DIR is set in the environment.
// Captures consecutive presented backbuffers (BGRA8) directly from D3D12Presenter::PaintAndPresentImpl
// into 24-bit BMP files + logs per-frame mean luma and near-black pixel ratio.
#pragma once

#include <d3d12.h>
#include <wrl/client.h>

#include <algorithm>
#include <atomic>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>

#include <rex/logging.h>

namespace r3hd_native120_cap {

inline constexpr uint32_t kMaxCaptures = 8;  // Hard policy cap (AGENTS.md: <= 8 readbacks/process)

struct Config {
  bool enabled = false;
  std::string dir;
  uint64_t start_present = 600;
  uint32_t count = 6;
};

inline const Config& GetConfig() {
  static const Config cfg = []() {
    Config c;
    const char* dir = std::getenv("R3HD_EXP_NATIVE_120_CAPTURE_DIR");
    if (!dir || !dir[0]) return c;
    c.enabled = true;
    c.dir = dir;
    if (const char* s = std::getenv("R3HD_EXP_NATIVE_120_CAPTURE_START")) {
      long long v = std::atoll(s);
      if (v >= 1) c.start_present = static_cast<uint64_t>(v);
    }
    if (const char* n = std::getenv("R3HD_EXP_NATIVE_120_CAPTURE_COUNT")) {
      int v = std::atoi(n);
      if (v >= 1) c.count = std::min<uint32_t>(static_cast<uint32_t>(v), kMaxCaptures);
    }
    REXLOG_INFO("G6P191 capture armed dir={} start_present={} count={}", c.dir, c.start_present, c.count);
    return c;
  }();
  return cfg;
}

inline bool Enabled() { return GetConfig().enabled; }

inline void WriteBmp24(const std::string& path, uint32_t w, uint32_t h, const uint8_t* src,
                       uint32_t row_pitch, double& out_mean_luma, double& out_black_pct) {
  const uint32_t dst_stride = ((w * 3u) + 3u) & ~3u;
  const uint32_t img_bytes = dst_stride * h;
  const uint32_t file_size = 54u + img_bytes;
  uint8_t hdr[54] = {};
  hdr[0] = 'B'; hdr[1] = 'M';
  std::memcpy(hdr + 2, &file_size, 4);
  const uint32_t off = 54u;
  std::memcpy(hdr + 10, &off, 4);
  const uint32_t bih = 40u;
  std::memcpy(hdr + 14, &bih, 4);
  const int32_t iw = static_cast<int32_t>(w);
  const int32_t ih = -static_cast<int32_t>(h);  // top-down BMP
  std::memcpy(hdr + 18, &iw, 4);
  std::memcpy(hdr + 22, &ih, 4);
  const uint16_t planes = 1, bpp = 24;
  std::memcpy(hdr + 26, &planes, 2);
  std::memcpy(hdr + 28, &bpp, 2);
  std::memcpy(hdr + 34, &img_bytes, 4);

  std::vector<uint8_t> row(dst_stride, 0);
  double luma_sum = 0.0;
  uint64_t near_black = 0;
  FILE* f = std::fopen(path.c_str(), "wb");
  if (f) std::fwrite(hdr, 1, sizeof(hdr), f);
  for (uint32_t y = 0; y < h; ++y) {
    const uint8_t* s = src + static_cast<size_t>(y) * row_pitch;
    for (uint32_t x = 0; x < w; ++x) {
      // DXGI backbuffer is B8G8R8A8_UNORM -> BMP 24-bit is B, G, R
      const uint8_t b = s[x * 4 + 0];
      const uint8_t g = s[x * 4 + 1];
      const uint8_t r = s[x * 4 + 2];
      row[x * 3 + 0] = b;
      row[x * 3 + 1] = g;
      row[x * 3 + 2] = r;
      const double lum = 0.2126 * r + 0.7152 * g + 0.0722 * b;
      luma_sum += lum;
      if (lum < 8.0) ++near_black;
    }
    if (f) std::fwrite(row.data(), 1, dst_stride, f);
  }
  if (f) std::fclose(f);
  const double n = static_cast<double>(w) * static_cast<double>(h);
  out_mean_luma = n > 0.0 ? (luma_sum / n) : 0.0;
  out_black_pct = n > 0.0 ? (100.0 * static_cast<double>(near_black) / n) : 0.0;
}

class Capturer {
 public:
  // Called right before RTV->PRESENT barrier in PaintAndPresentImpl.
  // Returns true if this call already transitioned back_buffer to PRESENT, closed & executed command_list.
  bool CaptureIfArmed(ID3D12Device* device, ID3D12CommandQueue* queue,
                      ID3D12GraphicsCommandList* cl, ID3D12Resource* back_buffer) {
    const Config& cfg = GetConfig();
    if (!cfg.enabled) return false;
    const uint64_t p = ++present_count_;
    if (p < cfg.start_present || captured_ >= cfg.count || captured_ >= kMaxCaptures) {
      return false;
    }
    D3D12_RESOURCE_DESC desc = back_buffer->GetDesc();
    D3D12_PLACED_SUBRESOURCE_FOOTPRINT fp{};
    UINT num_rows = 0;
    UINT64 row_size = 0, total_bytes = 0;
    device->GetCopyableFootprints(&desc, 0, 1, 0, &fp, &num_rows, &row_size, &total_bytes);

    if (!readback_ || readback_size_ < total_bytes) {
      readback_.Reset();
      D3D12_HEAP_PROPERTIES hp{};
      hp.Type = D3D12_HEAP_TYPE_READBACK;
      D3D12_RESOURCE_DESC rbd{};
      rbd.Dimension = D3D12_RESOURCE_DIMENSION_BUFFER;
      rbd.Width = total_bytes;
      rbd.Height = 1;
      rbd.DepthOrArraySize = 1;
      rbd.MipLevels = 1;
      rbd.SampleDesc.Count = 1;
      rbd.Layout = D3D12_TEXTURE_LAYOUT_ROW_MAJOR;
      if (FAILED(device->CreateCommittedResource(&hp, D3D12_HEAP_FLAG_NONE, &rbd,
                                                 D3D12_RESOURCE_STATE_COPY_DEST, nullptr,
                                                 IID_PPV_ARGS(&readback_)))) {
        return false;
      }
      readback_size_ = total_bytes;
    }
    if (!fence_) {
      if (FAILED(device->CreateFence(0, D3D12_FENCE_FLAG_NONE, IID_PPV_ARGS(&fence_)))) return false;
      fence_event_ = CreateEventW(nullptr, FALSE, FALSE, nullptr);
    }

    D3D12_RESOURCE_BARRIER b1{};
    b1.Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
    b1.Transition.pResource = back_buffer;
    b1.Transition.Subresource = D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES;
    b1.Transition.StateBefore = D3D12_RESOURCE_STATE_RENDER_TARGET;
    b1.Transition.StateAfter = D3D12_RESOURCE_STATE_COPY_SOURCE;
    cl->ResourceBarrier(1, &b1);

    D3D12_TEXTURE_COPY_LOCATION dst{};
    dst.pResource = readback_.Get();
    dst.Type = D3D12_TEXTURE_COPY_TYPE_PLACED_FOOTPRINT;
    dst.PlacedFootprint = fp;
    D3D12_TEXTURE_COPY_LOCATION src{};
    src.pResource = back_buffer;
    src.Type = D3D12_TEXTURE_COPY_TYPE_SUBRESOURCE_INDEX;
    src.SubresourceIndex = 0;
    cl->CopyTextureRegion(&dst, 0, 0, 0, &src, nullptr);

    D3D12_RESOURCE_BARRIER b2{};
    b2.Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
    b2.Transition.pResource = back_buffer;
    b2.Transition.Subresource = D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES;
    b2.Transition.StateBefore = D3D12_RESOURCE_STATE_COPY_SOURCE;
    b2.Transition.StateAfter = D3D12_RESOURCE_STATE_PRESENT;
    cl->ResourceBarrier(1, &b2);

    cl->Close();
    ID3D12CommandList* list = cl;
    queue->ExecuteCommandLists(1, &list);

    const uint64_t fv = ++fence_val_;
    if (SUCCEEDED(queue->Signal(fence_.Get(), fv))) {
      if (fence_->GetCompletedValue() < fv && fence_event_) {
        fence_->SetEventOnCompletion(fv, fence_event_);
        WaitForSingleObject(fence_event_, 5000);
      }
      void* mapped = nullptr;
      D3D12_RANGE rr{0, static_cast<SIZE_T>(total_bytes)};
      if (SUCCEEDED(readback_->Map(0, &rr, &mapped)) && mapped) {
        char fname[64];
        std::snprintf(fname, sizeof(fname), "/frame_%02u_p%06llu.bmp", captured_,
                      static_cast<unsigned long long>(p));
        const std::string out_path = cfg.dir + fname;
        double mean_luma = 0.0, black_pct = 0.0;
        WriteBmp24(out_path, static_cast<uint32_t>(desc.Width), desc.Height,
                   static_cast<const uint8_t*>(mapped) + fp.Offset, fp.Footprint.RowPitch,
                   mean_luma, black_pct);
        D3D12_RANGE wr{0, 0};
        readback_->Unmap(0, &wr);
        REXLOG_INFO("G6P191 capture idx={} present={} size={}x{} mean_luma={:.2f} near_black_pct={:.2f}",
                    captured_, static_cast<unsigned long long>(p),
                    static_cast<unsigned>(desc.Width), static_cast<unsigned>(desc.Height),
                    mean_luma, black_pct);
        ++captured_;
      }
    }
    return true;
  }

 private:
  uint64_t present_count_ = 0;
  uint32_t captured_ = 0;
  Microsoft::WRL::ComPtr<ID3D12Resource> readback_;
  uint64_t readback_size_ = 0;
  Microsoft::WRL::ComPtr<ID3D12Fence> fence_;
  HANDLE fence_event_ = nullptr;
  uint64_t fence_val_ = 0;
};

inline Capturer& Instance() {
  static Capturer c;
  return c;
}

}  // namespace r3hd_native120_cap
