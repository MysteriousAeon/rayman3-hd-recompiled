// See gpu_backend.h. R3HD_NATIVE_D3D12_DEBUG=1 turns on the validation layer and DRED (breadcrumbs, page faults); the
// messages go to native_renderer.log.
#include "gpu_backend.h"

#include <algorithm>
#include <cstdlib>
#include <vector>

#include "plume_d3d12.h"

namespace plume {
extern std::unique_ptr<RenderInterface> CreateD3D12Interface();
}

namespace r3plume {
namespace {

using namespace plume;

// This has to happen before the first D3D12 device of the process is created.
bool g_debug = false;
struct DebugAtStartup {
  DebugAtStartup() {
    if (!std::getenv("R3HD_NATIVE_D3D12_DEBUG")) return;
    g_debug = true;
    ID3D12Debug* dbg = nullptr;
    if (SUCCEEDED(D3D12GetDebugInterface(IID_PPV_ARGS(&dbg)))) {
      dbg->EnableDebugLayer();
      dbg->Release();
    }
    ID3D12DeviceRemovedExtendedDataSettings* dred = nullptr;
    if (SUCCEEDED(D3D12GetDebugInterface(IID_PPV_ARGS(&dred)))) {
      dred->SetAutoBreadcrumbsEnablement(D3D12_DRED_ENABLEMENT_FORCED_ON);
      dred->SetPageFaultEnablement(D3D12_DRED_ENABLEMENT_FORCED_ON);
      dred->Release();
    }
  }
} g_debugAtStartup;

class D3D12Backend final : public GpuBackend {
 public:
  const char* Name() const override { return "Direct3D 12"; }
  RenderShaderFormat ShaderFormat() const override { return RenderShaderFormat::DXIL; }
  std::unique_ptr<RenderInterface> CreateInterface() override { return CreateD3D12Interface(); }

  std::string Attach(RenderDevice* device, FILE* log) override {
    device_ = static_cast<D3D12Device*>(device);
    if (log) std::fprintf(log, "pictures without waiting for the screen (tearing): %s\n", device_->renderInterface->allowTearing ? "yes" : "no");
    if (g_debug && SUCCEEDED(device_->d3d->QueryInterface(IID_PPV_ARGS(&info_)))) {
      info_->SetBreakOnSeverity(D3D12_MESSAGE_SEVERITY_CORRUPTION, FALSE);
      info_->SetBreakOnSeverity(D3D12_MESSAGE_SEVERITY_ERROR, FALSE);
      info_->SetBreakOnSeverity(D3D12_MESSAGE_SEVERITY_WARNING, FALSE);
      if (log) std::fprintf(log, "D3D12 validation layer active\n");
    }
    return {};
  }

  bool Valid(const RenderPipeline* pipeline) const override {
    if (!pipeline) return false;
    const auto* base = static_cast<const D3D12Pipeline*>(pipeline);
    return base->type == D3D12Pipeline::Type::Compute ? static_cast<const D3D12ComputePipeline*>(base)->d3d != nullptr
                                                      : static_cast<const D3D12GraphicsPipeline*>(base)->d3d != nullptr;
  }
  bool Valid(const RenderTexture* texture) const override {
    return texture && static_cast<const D3D12Texture*>(texture)->d3d;
  }
  long ListError(const RenderCommandList* list) const override {
    const HRESULT hr = static_cast<const D3D12CommandList*>(list)->lastCloseResult;
    return FAILED(hr) ? long(hr) : 0;
  }

  void SetBufferCount(RenderSwapChain* swap, uint32_t count) const override {
    auto* s = static_cast<D3D12SwapChain*>(swap);
    for (D3D12Texture& t : s->textures) {  // ResizeBuffers fails while somebody holds a picture
      if (t.d3d) t.d3d->Release();
      t.d3d = nullptr;
    }
    if (FAILED(s->d3d->ResizeBuffers(count, 0, 0, DXGI_FORMAT_UNKNOWN, s->swapChainFlags))) return;
    s->textures.resize(count);
    for (D3D12Texture& t : s->textures) {
      t.device = s->textures[0].device;
      t.desc = s->textures[0].desc;
    }
    s->desc.textureCount = count;
  }

  Memory MemoryUse() const override {
    DXGI_QUERY_VIDEO_MEMORY_INFO local{}, sys{};
    IDXGIAdapter3* a3 = nullptr;
    if (device_->adapter && SUCCEEDED(device_->adapter->QueryInterface(IID_PPV_ARGS(&a3)))) {
      a3->QueryVideoMemoryInfo(0, DXGI_MEMORY_SEGMENT_GROUP_LOCAL, &local);
      a3->QueryVideoMemoryInfo(0, DXGI_MEMORY_SEGMENT_GROUP_NON_LOCAL, &sys);
      a3->Release();
    }
    return {local.CurrentUsage / 1048576.0, local.Budget / 1048576.0, sys.CurrentUsage / 1048576.0, sys.Budget / 1048576.0};
  }

  std::string DriverId() const override {
    DXGI_ADAPTER_DESC desc{};
    LARGE_INTEGER driver{};
    if (device_->adapter) {
      device_->adapter->GetDesc(&desc);
      device_->adapter->CheckInterfaceSupport(__uuidof(IDXGIDevice), &driver);
    }
    char id[64];
    std::snprintf(id, sizeof(id), "%04x:%04x %016llx", desc.VendorId, desc.DeviceId, static_cast<unsigned long long>(driver.QuadPart));
    return id;
  }

  void Diagnose(const char* where, FILE* log) override {
    if (info_ && g_debug && log) {
      const UINT64 n = info_->GetNumStoredMessages();
      for (UINT64 i = 0; i < n; ++i) {
        SIZE_T len = 0;
        info_->GetMessage(i, nullptr, &len);
        std::vector<char> buf(len);
        auto* m = reinterpret_cast<D3D12_MESSAGE*>(buf.data());
        if (SUCCEEDED(info_->GetMessage(i, m, &len)))
          std::fprintf(log, "[%s] sev=%d id=%d %.*s\n", where, int(m->Severity), int(m->ID), int(m->DescriptionByteLength),
                       m->pDescription);
      }
      info_->ClearStoredMessages();
    }
    const HRESULT removed = device_->d3d->GetDeviceRemovedReason();
    if (removed == S_OK || lost_ || !log) return;
    lost_ = true;
    std::fprintf(log, "[%s] DEVICE LOST: 0x%08lX\n", where, static_cast<unsigned long>(removed));
    ID3D12DeviceRemovedExtendedData* dred = nullptr;
    if (SUCCEEDED(device_->d3d->QueryInterface(IID_PPV_ARGS(&dred)))) {
      D3D12_DRED_AUTO_BREADCRUMBS_OUTPUT bc = {};
      if (SUCCEEDED(dred->GetAutoBreadcrumbsOutput(&bc))) {
        for (const D3D12_AUTO_BREADCRUMB_NODE* n = bc.pHeadAutoBreadcrumbNode; n; n = n->pNext) {
          const UINT done = n->pLastBreadcrumbValue ? *n->pLastBreadcrumbValue : 0;
          std::fprintf(log, "  command list: %u operations, %u completed\n", n->BreadcrumbCount, done);
          for (UINT k = (done > 8 ? done - 8 : 0); k < n->BreadcrumbCount && k < done + 4; ++k)
            std::fprintf(log, "    %s op %u = %d\n", k == done ? ">>" : "  ", k, int(n->pCommandHistory[k]));
        }
      }
      D3D12_DRED_PAGE_FAULT_OUTPUT pf = {};
      if (SUCCEEDED(dred->GetPageFaultAllocationOutput(&pf)))
        std::fprintf(log, "  page fault at GPU address 0x%llX\n", static_cast<unsigned long long>(pf.PageFaultVA));
      dred->Release();
    }
    std::fflush(log);
  }

  RenderFormat ShadowMapFormat() const override { return RenderFormat::R32_TYPELESS; }
  RenderFormat ShadowReadFormat() const override { return RenderFormat::R32_FLOAT; }

 private:
  D3D12Device* device_ = nullptr;
  ID3D12InfoQueue* info_ = nullptr;
  bool lost_ = false;
};

}  // namespace

std::unique_ptr<GpuBackend> CreateD3D12Backend();
std::unique_ptr<GpuBackend> CreateD3D12Backend() { return std::make_unique<D3D12Backend>(); }

}  // namespace r3plume
