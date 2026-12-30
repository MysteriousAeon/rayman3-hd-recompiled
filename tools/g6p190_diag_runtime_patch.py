"""G6-P190: log the DXGI UMD graphics driver version once at D3D12 adapter init.
G6-P199 (D-422): the default adapter policy prefers the high-performance GPU on hybrid systems unless the person chose
a GPU for this application in Windows Graphics settings, and logs every adapter with the selection reason.

Host-only, one-shot at D3D12Provider::Initialize (zero steady-state overhead, no WMI, no serial IDs; the registry is
only read, for this executable's own Windows Graphics preference). Installs tools/g6p199_gpu_preference.h to
external/rexglue-sdk/include/rex/.

G6-P288 (D-517): on a computer with fewer than six logical processors the runtime wrote the same warning at every refresh of the
screen, 60 lines a second. It says it once now.
"""
from pathlib import Path
import shutil

from m8_runtime_patch import SDK, patch_once

PROVIDER = 'src/ui/d3d12/d3d12_provider.cpp'
ROOT = Path(__file__).resolve().parents[1]
GPU_HEADER_SRC = ROOT / 'tools' / 'g6p199_gpu_preference.h'
GPU_HEADER_DST = SDK / 'include' / 'rex' / 'g6p199_gpu_preference.h'

INCLUDE_OLD = '#include <malloc.h>\n'
INCLUDE_NEW = (
    '#include <malloc.h>\n'
    '\n'
    '#include <dxgi1_6.h>\n'
    '#include <rex/g6p199_gpu_preference.h>\n'
)

CVAR_OLD = (
    'REXCVAR_DEFINE_INT32(d3d12_adapter, -1, "UI/D3D12",\n'
    '                     "Index of the DXGI adapter to use (-1 for any physical, -2 for WARP)")\n'
    '    .lifecycle(rex::cvar::Lifecycle::kInitOnly);\n'
)
CVAR_NEW = CVAR_OLD + (
    '\n'
    '// G6-P199 (D-422): with d3d12_adapter = -1, prefer the high-performance adapter unless the person chose a GPU for\n'
    '// this application in Windows Graphics settings. false restores the operating system\'s default order.\n'
    'REXCVAR_DEFINE_BOOL(d3d12_prefer_high_performance, true, "UI/D3D12",\n'
    '                    "Prefer the high-performance GPU when no adapter index or Windows app preference is set")\n'
    '    .lifecycle(rex::cvar::Lifecycle::kInitOnly);\n'
)

CHOOSE_OLD = (
    '  // Choose the adapter.\n'
    '  uint32_t adapter_index = 0;\n'
    '  IDXGIAdapter1* adapter = nullptr;\n'
    '  while (dxgi_factory->EnumAdapters1(adapter_index, &adapter) == S_OK) {\n'
    '    DXGI_ADAPTER_DESC1 adapter_desc;\n'
    '    if (SUCCEEDED(adapter->GetDesc1(&adapter_desc))) {\n'
    '      if (SUCCEEDED(pfn_d3d12_create_device_(adapter, D3D_FEATURE_LEVEL_11_0, _uuidof(ID3D12Device),\n'
    '                                             nullptr))) {\n'
    '        if (REXCVAR_GET(d3d12_adapter) >= 0) {\n'
    '          if (adapter_index == REXCVAR_GET(d3d12_adapter)) {\n'
    '            break;\n'
    '          }\n'
    '        } else if (REXCVAR_GET(d3d12_adapter) == -2) {\n'
    '          if (adapter_desc.Flags & DXGI_ADAPTER_FLAG_SOFTWARE) {\n'
    '            break;\n'
    '          }\n'
    '        } else {\n'
    '          if (!(adapter_desc.Flags & DXGI_ADAPTER_FLAG_SOFTWARE)) {\n'
    '            break;\n'
    '          }\n'
    '        }\n'
    '      }\n'
    '    }\n'
    '    adapter->Release();\n'
    '    adapter = nullptr;\n'
    '    ++adapter_index;\n'
    '  }\n'
)
CHOOSE_NEW = (
    '  // Choose the adapter.\n'
    '  // G6-P199 (D-422): see rex/g6p199_gpu_preference.h. An explicit index and WARP keep the original order and\n'
    '  // rules; the default prefers the high-performance adapter unless Windows holds a per-application choice.\n'
    '  IDXGIAdapter1* adapter = nullptr;\n'
    '  {\n'
    '    const int user_gpu_preference = r3hd_gpu::ReadUserGpuPreference();\n'
    '    IDXGIFactory6* dxgi_factory6 = nullptr;\n'
    '    if (FAILED(dxgi_factory->QueryInterface(IID_PPV_ARGS(&dxgi_factory6)))) {\n'
    '      dxgi_factory6 = nullptr;\n'
    '    }\n'
    '    const r3hd_gpu::Decision gpu_decision =\n'
    '        r3hd_gpu::Decide(REXCVAR_GET(d3d12_adapter), REXCVAR_GET(d3d12_prefer_high_performance),\n'
    '                         user_gpu_preference, dxgi_factory6 != nullptr);\n'
    '    auto enum_adapter = [&](uint32_t index, r3hd_gpu::Order order, IDXGIAdapter1** out) -> bool {\n'
    '      if (order == r3hd_gpu::Order::kHighPerformance) {\n'
    '        return SUCCEEDED(dxgi_factory6->EnumAdapterByGpuPreference(\n'
    '            index, DXGI_GPU_PREFERENCE_HIGH_PERFORMANCE, IID_PPV_ARGS(out)));\n'
    '      }\n'
    '      return dxgi_factory->EnumAdapters1(index, out) == S_OK;\n'
    '    };\n'
    '    auto choose_adapter = [&](r3hd_gpu::Order order, bool log_each) -> IDXGIAdapter1* {\n'
    '      IDXGIAdapter1* chosen = nullptr;\n'
    '      IDXGIAdapter1* candidate = nullptr;\n'
    '      for (uint32_t adapter_index = 0; enum_adapter(adapter_index, order, &candidate); ++adapter_index) {\n'
    '        DXGI_ADAPTER_DESC1 adapter_desc;\n'
    '        if (SUCCEEDED(candidate->GetDesc1(&adapter_desc))) {\n'
    '          const bool software = (adapter_desc.Flags & DXGI_ADAPTER_FLAG_SOFTWARE) != 0;\n'
    '          const bool usable = SUCCEEDED(pfn_d3d12_create_device_(\n'
    '              candidate, D3D_FEATURE_LEVEL_11_0, _uuidof(ID3D12Device), nullptr));\n'
    '          if (log_each) {\n'
    '            char name[256]{};\n'
    '            WideCharToMultiByte(CP_UTF8, 0, adapter_desc.Description, -1, name, int(sizeof(name)) - 1,\n'
    '                                nullptr, nullptr);\n'
    '            REXGPU_INFO(\n'
    '                "R3HD_GPU adapter order={} index={} name=\\"{}\\" vendor=0x{:04X} device=0x{:04X} "\n'
    '                "dedicated_mb={} shared_mb={} software={} d3d12_fl11={}",\n'
    '                order == r3hd_gpu::Order::kHighPerformance ? "high_performance" : "os_default",\n'
    '                adapter_index, name, adapter_desc.VendorId, adapter_desc.DeviceId,\n'
    '                uint64_t(adapter_desc.DedicatedVideoMemory >> 20),\n'
    '                uint64_t(adapter_desc.SharedSystemMemory >> 20), software ? 1 : 0, usable ? 1 : 0);\n'
    '          }\n'
    '          if (!chosen && usable) {\n'
    '            bool take;\n'
    '            if (REXCVAR_GET(d3d12_adapter) >= 0) {\n'
    '              take = adapter_index == uint32_t(REXCVAR_GET(d3d12_adapter));\n'
    '            } else if (REXCVAR_GET(d3d12_adapter) == -2) {\n'
    '              take = software;\n'
    '            } else {\n'
    '              take = !software;\n'
    '            }\n'
    '            if (take) {\n'
    '              chosen = candidate;\n'
    '              candidate = nullptr;\n'
    '            }\n'
    '          }\n'
    '        }\n'
    '        if (candidate) {\n'
    '          candidate->Release();\n'
    '          candidate = nullptr;\n'
    '        }\n'
    '        if (chosen && !log_each) {\n'
    '          break;\n'
    '        }\n'
    '      }\n'
    '      return chosen;\n'
    '    };\n'
    '    bool gpu_fallback = false;\n'
    '    adapter = choose_adapter(gpu_decision.order, true);\n'
    '    if (!adapter && gpu_decision.order == r3hd_gpu::Order::kHighPerformance) {\n'
    '      gpu_fallback = true;\n'
    '      adapter = choose_adapter(r3hd_gpu::Order::kOsDefault, true);\n'
    '    }\n'
    '    REXGPU_INFO("R3HD_GPU select policy={} windows_app_preference={} order={} fallback={} found={}",\n'
    '                r3hd_gpu::ReasonName(gpu_decision.reason),\n'
    '                r3hd_gpu::UserPreferenceName(user_gpu_preference),\n'
    '                gpu_decision.order == r3hd_gpu::Order::kHighPerformance && !gpu_fallback\n'
    '                    ? "high_performance"\n'
    '                    : "os_default",\n'
    '                gpu_fallback ? 1 : 0, adapter ? 1 : 0);\n'
    '    if (dxgi_factory6) {\n'
    '      dxgi_factory6->Release();\n'
    '    }\n'
    '  }\n'
)

if __name__ == '__main__':
    shutil.copyfile(GPU_HEADER_SRC, GPU_HEADER_DST)
    patch_once(PROVIDER, [(
        '      REXGPU_INFO("DXGI adapter: {} (vendor 0x{:04X}, device 0x{:04X})", adapter_name_mb,\n'
        '                  adapter_desc.VendorId, adapter_desc.DeviceId);\n'
        '    }\n'
        '  }\n'
        '\n'
        '  // Create the Direct3D 12 device.\n',
        '      REXGPU_INFO("DXGI adapter: {} (vendor 0x{:04X}, device 0x{:04X})", adapter_name_mb,\n'
        '                  adapter_desc.VendorId, adapter_desc.DeviceId);\n'
        '    }\n'
        '  }\n'
        '  {  // G6-P190: log the DXGI UMD graphics driver version once at D3D12 init.\n'
        '    LARGE_INTEGER umd_version{};\n'
        '    if (SUCCEEDED(adapter->CheckInterfaceSupport(__uuidof(IDXGIDevice), &umd_version))) {\n'
        '      REXGPU_INFO("DXGI driver: {}.{}.{}.{}", HIWORD(umd_version.HighPart),\n'
        '                  LOWORD(umd_version.HighPart), HIWORD(umd_version.LowPart),\n'
        '                  LOWORD(umd_version.LowPart));\n'
        '    }\n'
        '  }\n'
        '\n'
        '  // Create the Direct3D 12 device.\n',
    ), (INCLUDE_OLD, INCLUDE_NEW), (CVAR_OLD, CVAR_NEW), (CHOOSE_OLD, CHOOSE_NEW)])
    patch_once('src/system/xthread.cpp', [(
        '    REXSYS_WARN("Too few processor cores - scheduling will be wonky");\n',
        '    static std::atomic_flag said;  // G6-P288 (D-517): once, not at every refresh of the screen\n'
        '    if (!said.test_and_set()) REXSYS_WARN("Too few processor cores - scheduling will be wonky");\n',
    )])
