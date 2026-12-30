// G6-P274 (D-503): the time stamps of r3hd_gpu_time.h with Direct3D 12.
#pragma once
#include <rex/r3hd_gpu_time.h>
#include <rex/ui/d3d12/d3d12_api.h>

namespace r3hd_gpu_time {

class D3D12 {
 public:
  void Begin(ID3D12Device* device, ID3D12CommandQueue* queue, ID3D12GraphicsCommandList* list, uint64_t submission) {
    open_ = false;
    if (!Ready(device, queue)) return;
    list->EndQuery(heap_.Get(), D3D12_QUERY_TYPE_TIMESTAMP, Frames::Slot(submission) * 2);
    open_ = true;
  }
  void End(ID3D12GraphicsCommandList* list, uint64_t submission) {
    if (!open_) return;
    const UINT at = Frames::Slot(submission) * 2;
    list->EndQuery(heap_.Get(), D3D12_QUERY_TYPE_TIMESTAMP, at + 1);
    list->ResolveQueryData(heap_.Get(), D3D12_QUERY_TYPE_TIMESTAMP, at, 2, buffer_.Get(), at * sizeof(uint64_t));
    frames_.Recorded(submission);
  }
  uint32_t FrameEnd(uint64_t last, uint64_t completed) {
    frames_.FrameEnd(last);
    if (!stamps_) return 0;
    return frames_.Take(completed, us_per_tick_, [&](uint32_t slot, uint64_t& begin, uint64_t& end) {
      begin = stamps_[slot * 2], end = stamps_[slot * 2 + 1];
      return true;
    });
  }

 private:
  bool Ready(ID3D12Device* device, ID3D12CommandQueue* queue) {
    if (stamps_ || failed_) return !failed_;
    failed_ = true;
    UINT64 hz = 0;
    if (FAILED(queue->GetTimestampFrequency(&hz)) || !hz) return false;
    us_per_tick_ = 1e6 / double(hz);
    D3D12_QUERY_HEAP_DESC heap = {};
    heap.Type = D3D12_QUERY_HEAP_TYPE_TIMESTAMP;
    heap.Count = Frames::kSlots * 2;
    if (FAILED(device->CreateQueryHeap(&heap, IID_PPV_ARGS(&heap_)))) return false;
    D3D12_HEAP_PROPERTIES place = {};
    place.Type = D3D12_HEAP_TYPE_READBACK;
    D3D12_RESOURCE_DESC desc = {};
    desc.Dimension = D3D12_RESOURCE_DIMENSION_BUFFER;
    desc.Width = Frames::kSlots * 2 * sizeof(uint64_t);
    desc.Height = desc.DepthOrArraySize = desc.MipLevels = 1;
    desc.SampleDesc.Count = 1;
    desc.Layout = D3D12_TEXTURE_LAYOUT_ROW_MAJOR;
    if (FAILED(device->CreateCommittedResource(&place, D3D12_HEAP_FLAG_NONE, &desc, D3D12_RESOURCE_STATE_COPY_DEST, nullptr,
                                               IID_PPV_ARGS(&buffer_)))) {
      return false;
    }
    void* data = nullptr;
    if (FAILED(buffer_->Map(0, nullptr, &data)) || !data) return false;
    stamps_ = static_cast<const volatile uint64_t*>(data);  // stays mapped
    failed_ = false;
    return true;
  }
  Frames frames_;
  Microsoft::WRL::ComPtr<ID3D12QueryHeap> heap_;
  Microsoft::WRL::ComPtr<ID3D12Resource> buffer_;
  const volatile uint64_t* stamps_ = nullptr;
  double us_per_tick_ = 0;
  bool open_ = false, failed_ = false;
};

}  // namespace r3hd_gpu_time
