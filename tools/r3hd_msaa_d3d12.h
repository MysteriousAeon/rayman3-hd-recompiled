// G6-P242: the Direct3D 12 part of the multisampled world (what and when: rex/r3hd_msaa.h). Included by
// src/graphics/d3d12/render_target_cache.cpp only. One object per renderer; the command processor's thread uses it.
#pragma once
#include <wrl/client.h>

#include <rex/r3hd_msaa.h>
#include <rex/r3hd_msaa_shaders.h>

namespace r3hd_msaa {

class D3D12Pass {
 public:
  struct Target {  // a render target of the cache, 1 sample
    ID3D12Resource* resource;
    D3D12_RESOURCE_STATES state;   // now, and again afterwards
    D3D12_CPU_DESCRIPTOR_HANDLE view;
    DXGI_FORMAT draw_format, read_format, stencil_format = DXGI_FORMAT_UNKNOWN;
  };
  Policy policy;
  bool ready() const { return color_ && depth_; }
  D3D12_CPU_DESCRIPTOR_HANDLE color_view() const { return views_->GetCPUDescriptorHandleForHeapStart(); }
  D3D12_CPU_DESCRIPTOR_HANDLE depth_view() const { return depth_views_->GetCPUDescriptorHandleForHeapStart(); }

  // The renderer's two targets into the four samples. False: nothing was changed and the frame goes on with one sample.
  bool Begin(rex::graphics::d3d12::D3D12CommandProcessor& processor, bool blend, const Target& color, const Target& depth,
             uint32_t width, uint32_t height) {
    if ((blend && !ready()) || !Prepare(processor, color, depth, width, height)) return false;
    source_color_ = color; source_depth_ = depth;
    if (blend)
      return Copy(processor, blend_.Get(), color.resource, color.state, color.read_format, false, nullptr, depth.state,
                  depth.read_format, DXGI_FORMAT_UNKNOWN, color_view(), depth_view());
    return Copy(processor, load_.Get(), color.resource, color.state, color.read_format, false, depth.resource, depth.state,
                depth.read_format, DXGI_FORMAT_UNKNOWN, color_view(), depth_view());
  }
  bool End(rex::graphics::d3d12::D3D12CommandProcessor& processor) {
    return Copy(processor, store_.Get(), color_.Get(), D3D12_RESOURCE_STATE_RENDER_TARGET, source_color_.read_format, true,
                depth_.Get(), D3D12_RESOURCE_STATE_DEPTH_WRITE, source_depth_.read_format,
                policy.mark() ? source_depth_.stencil_format : DXGI_FORMAT_UNKNOWN, source_color_.view,
                source_depth_.view);
  }
  void Used(rex::graphics::d3d12::D3D12CommandProcessor& processor) { last_use_ = processor.GetCurrentSubmission(); }
  // The option was switched off: give the memory back once the GPU has finished with it.
  void ReleaseWhenIdle(rex::graphics::d3d12::D3D12CommandProcessor& processor) {
    if ((!ready() && !failed_) || policy.active() || processor.GetCompletedSubmission() < last_use_) return;
    Release();
    REXGPU_INFO("R3HD msaa=off world target released");
  }
  // Only when the GPU has finished with them (the renderer clears its caches at such a point).
  void Release() { color_.Reset(); depth_.Reset(); policy.Reset(); failed_ = false; }
  void Shutdown() { Release(); load_.Reset(); store_.Reset(); mark_.Reset(); blend_.Reset(); signature_.Reset(); views_.Reset(); depth_views_.Reset(); }

 private:
  template <typename T> using Ptr = Microsoft::WRL::ComPtr<T>;

  bool Prepare(rex::graphics::d3d12::D3D12CommandProcessor& processor, const Target& color, const Target& depth,
               uint32_t width, uint32_t height) {
    if (failed_) return false;
    if (ready() && width == width_ && height == height_ && color.draw_format == color_format_ && depth.draw_format == depth_format_)
      return true;
    if (ready()) return false;  // another format in the same renderer: this title has none
    ID3D12Device* const device = processor.GetD3D12Provider().GetDevice();
    failed_ = !Create(processor, device, color, depth, width, height);
    if (failed_) {
      color_.Reset(); depth_.Reset();
      REXGPU_WARN("R3HD msaa: no memory or no support for {}x{} with 4 samples, the world keeps one", width, height);
      return false;
    }
    width_ = width; height_ = height; color_format_ = color.draw_format; depth_format_ = depth.draw_format;
    REXGPU_INFO("R3HD msaa=4x world target {}x{} ready, {:.0f} MiB", width, height, double(width) * height * 32 / 1048576);
    return true;
  }

  bool Create(rex::graphics::d3d12::D3D12CommandProcessor& processor, ID3D12Device* device, const Target& color,
              const Target& depth, uint32_t width, uint32_t height) {
    for (DXGI_FORMAT format : {color.draw_format, depth.draw_format}) {
      D3D12_FEATURE_DATA_MULTISAMPLE_QUALITY_LEVELS levels = {format, 4, D3D12_MULTISAMPLE_QUALITY_LEVELS_FLAG_NONE, 0};
      if (FAILED(device->CheckFeatureSupport(D3D12_FEATURE_MULTISAMPLE_QUALITY_LEVELS, &levels, sizeof(levels))) || !levels.NumQualityLevels)
        return false;
    }
    D3D12_DESCRIPTOR_HEAP_DESC heap = {D3D12_DESCRIPTOR_HEAP_TYPE_RTV, 1, D3D12_DESCRIPTOR_HEAP_FLAG_NONE, 0};
    if (!views_ && FAILED(device->CreateDescriptorHeap(&heap, IID_PPV_ARGS(&views_)))) return false;
    heap.Type = D3D12_DESCRIPTOR_HEAP_TYPE_DSV;
    if (!depth_views_ && FAILED(device->CreateDescriptorHeap(&heap, IID_PPV_ARGS(&depth_views_)))) return false;

    D3D12_RESOURCE_DESC desc = color.resource->GetDesc();
    desc.Width = width; desc.Height = height; desc.SampleDesc.Count = 4; desc.SampleDesc.Quality = 0; desc.Alignment = 0;
    D3D12_CLEAR_VALUE clear = {};
    clear.Format = color.draw_format;
    if (FAILED(device->CreateCommittedResource(&rex::ui::d3d12::util::kHeapPropertiesDefault, D3D12_HEAP_FLAG_NONE, &desc,
                                               D3D12_RESOURCE_STATE_RENDER_TARGET, &clear, IID_PPV_ARGS(&color_))))
      return false;
    desc.Format = depth.resource->GetDesc().Format; desc.Flags = depth.resource->GetDesc().Flags;
    clear.Format = depth.draw_format; clear.DepthStencil = {1.0f, 0};
    if (FAILED(device->CreateCommittedResource(&rex::ui::d3d12::util::kHeapPropertiesDefault, D3D12_HEAP_FLAG_NONE, &desc,
                                               D3D12_RESOURCE_STATE_DEPTH_WRITE, &clear, IID_PPV_ARGS(&depth_))))
      return false;
    color_->SetName(L"R3HD msaa color"); depth_->SetName(L"R3HD msaa depth");
    D3D12_RENDER_TARGET_VIEW_DESC rtv = {}; rtv.Format = color.draw_format; rtv.ViewDimension = D3D12_RTV_DIMENSION_TEXTURE2DMS;
    device->CreateRenderTargetView(color_.Get(), &rtv, color_view());
    D3D12_DEPTH_STENCIL_VIEW_DESC dsv = {}; dsv.Format = depth.draw_format; dsv.ViewDimension = D3D12_DSV_DIMENSION_TEXTURE2DMS;
    device->CreateDepthStencilView(depth_.Get(), &dsv, depth_view());

    if (!signature_) {
      D3D12_DESCRIPTOR_RANGE ranges[2] = {}; D3D12_ROOT_PARAMETER parameters[2] = {};
      for (UINT i = 0; i < 2; ++i) {
        ranges[i] = {D3D12_DESCRIPTOR_RANGE_TYPE_SRV, 1, i, 0, 0};
        parameters[i].ParameterType = D3D12_ROOT_PARAMETER_TYPE_DESCRIPTOR_TABLE;
        parameters[i].DescriptorTable = {1, &ranges[i]};
        parameters[i].ShaderVisibility = D3D12_SHADER_VISIBILITY_PIXEL;
      }
      D3D12_ROOT_SIGNATURE_DESC signature = {2, parameters, 0, nullptr, D3D12_ROOT_SIGNATURE_FLAG_NONE};
      signature_.Attach(rex::ui::d3d12::util::CreateRootSignature(processor.GetD3D12Provider(), signature));
      if (!signature_) return false;
    }
    D3D12_GRAPHICS_PIPELINE_STATE_DESC p = {};
    p.pRootSignature = signature_.Get();
    p.VS = {kFullScreenVs, sizeof(kFullScreenVs)};
    p.BlendState.RenderTarget[0].RenderTargetWriteMask = D3D12_COLOR_WRITE_ENABLE_ALL;
    p.SampleMask = UINT_MAX;
    p.RasterizerState.FillMode = D3D12_FILL_MODE_SOLID; p.RasterizerState.CullMode = D3D12_CULL_MODE_NONE;
    p.DepthStencilState.DepthEnable = TRUE; p.DepthStencilState.DepthWriteMask = D3D12_DEPTH_WRITE_MASK_ALL;
    p.DepthStencilState.DepthFunc = D3D12_COMPARISON_FUNC_ALWAYS;
    p.DepthStencilState.StencilEnable = TRUE;  // both copies write their reference, 0, as the title's clear has done
    p.DepthStencilState.StencilWriteMask = 0xFF; p.DepthStencilState.StencilReadMask = 0xFF;
    p.DepthStencilState.FrontFace = p.DepthStencilState.BackFace = {
        D3D12_STENCIL_OP_KEEP, D3D12_STENCIL_OP_KEEP, D3D12_STENCIL_OP_REPLACE, D3D12_COMPARISON_FUNC_ALWAYS};
    p.PrimitiveTopologyType = D3D12_PRIMITIVE_TOPOLOGY_TYPE_TRIANGLE;
    p.NumRenderTargets = 1; p.RTVFormats[0] = color.draw_format; p.DSVFormat = depth.draw_format;
    p.PS = {kLoadPs, sizeof(kLoadPs)}; p.SampleDesc.Count = 4;
    if (!load_ && FAILED(device->CreateGraphicsPipelineState(&p, IID_PPV_ARGS(&load_)))) return false;
    p.PS = {kStorePs, sizeof(kStorePs)}; p.SampleDesc.Count = 1;
    if (!store_ && FAILED(device->CreateGraphicsPipelineState(&p, IID_PPV_ARGS(&store_)))) return false;
    p.PS = {kMarkPs, sizeof(kMarkPs)}; p.DepthStencilState.DepthEnable = FALSE;
    p.DepthStencilState.DepthWriteMask = D3D12_DEPTH_WRITE_MASK_ZERO; p.BlendState.RenderTarget[0].RenderTargetWriteMask = 0;
    if (!mark_ && FAILED(device->CreateGraphicsPipelineState(&p, IID_PPV_ARGS(&mark_)))) return false;
    p.PS = {kBlendPs, sizeof(kBlendPs)}; p.SampleDesc.Count = 4; p.DepthStencilState.StencilEnable = FALSE;
    p.BlendState.RenderTarget[0].RenderTargetWriteMask = D3D12_COLOR_WRITE_ENABLE_ALL;
    return blend_ || SUCCEEDED(device->CreateGraphicsPipelineState(&p, IID_PPV_ARGS(&blend_)));
  }

  bool Copy(rex::graphics::d3d12::D3D12CommandProcessor& processor, ID3D12PipelineState* pipeline, ID3D12Resource* from_color,
            D3D12_RESOURCE_STATES color_state, DXGI_FORMAT color_format, bool samples, ID3D12Resource* from_depth,
            D3D12_RESOURCE_STATES depth_state, DXGI_FORMAT depth_format, DXGI_FORMAT stencil_format,
            D3D12_CPU_DESCRIPTOR_HANDLE to_color,
            D3D12_CPU_DESCRIPTOR_HANDLE to_depth) {
    rex::ui::d3d12::util::DescriptorCpuGpuHandlePair handles[3];
    if (!processor.RequestOneUseSingleViewDescriptors(3, handles)) return false;
    ID3D12Device* const device = processor.GetD3D12Provider().GetDevice();
    D3D12_SHADER_RESOURCE_VIEW_DESC srv = {};
    srv.Shader4ComponentMapping = D3D12_DEFAULT_SHADER_4_COMPONENT_MAPPING;
    srv.ViewDimension = samples ? D3D12_SRV_DIMENSION_TEXTURE2DMS : D3D12_SRV_DIMENSION_TEXTURE2D;
    if (!samples) srv.Texture2D.MipLevels = 1;
    srv.Format = color_format; device->CreateShaderResourceView(from_color, &srv, handles[0].first);
    srv.Format = depth_format;
    if (from_depth) device->CreateShaderResourceView(from_depth, &srv, handles[1].first);
    if (stencil_format != DXGI_FORMAT_UNKNOWN) {
      srv.Format = stencil_format; device->CreateShaderResourceView(from_depth, &srv, handles[2].first);
    }
    constexpr D3D12_RESOURCE_STATES kRead = D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE;
    processor.PushTransitionBarrier(from_color, color_state, kRead);
    if (from_depth) processor.PushTransitionBarrier(from_depth, depth_state, kRead);
    processor.SubmitBarriers();
    auto& list = processor.GetDeferredCommandList();
    list.D3DOMSetRenderTargets(1, &to_color, FALSE, &to_depth);
    processor.SetExternalPipeline(pipeline);
    processor.SetExternalGraphicsRootSignature(signature_.Get());
    list.D3DSetGraphicsRootDescriptorTable(0, handles[0].second);
    if (from_depth) list.D3DSetGraphicsRootDescriptorTable(1, handles[1].second);
    processor.SetViewport({0, 0, float(width_), float(height_), 0, 1});
    processor.SetScissorRect({0, 0, LONG(width_), LONG(height_)});
    processor.SetPrimitiveTopology(D3D_PRIMITIVE_TOPOLOGY_TRIANGLELIST);
    processor.SetStencilReference(0);
    list.D3DDrawInstanced(3, 1, 0, 0);
    if (stencil_format != DXGI_FORMAT_UNKNOWN) {
      processor.SetExternalPipeline(mark_.Get());
      list.D3DSetGraphicsRootDescriptorTable(1, handles[2].second);
      processor.SetStencilReference(policy.mark());
      list.D3DDrawInstanced(3, 1, 0, 0);
    }
    processor.PushTransitionBarrier(from_color, kRead, color_state);
    if (from_depth) processor.PushTransitionBarrier(from_depth, kRead, depth_state);
    return true;
  }

  Ptr<ID3D12Resource> color_, depth_;
  Ptr<ID3D12DescriptorHeap> views_, depth_views_;
  Ptr<ID3D12RootSignature> signature_;
  Ptr<ID3D12PipelineState> load_, store_, mark_, blend_;
  Target source_color_ = {}, source_depth_ = {};
  uint32_t width_ = 0, height_ = 0;
  DXGI_FORMAT color_format_ = DXGI_FORMAT_UNKNOWN, depth_format_ = DXGI_FORMAT_UNKNOWN;
  bool failed_ = false;
  uint64_t last_use_ = 0;
};

}  // namespace r3hd_msaa
