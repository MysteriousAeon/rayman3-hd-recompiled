// Intermediate frames for the native renderer: the algorithm of tools/g6p184_framegen_shaders_src.py as pixel shader
// passes (r3_framegen.hlsl). This class only knows the interface of Plume.
// Use per frame: Capture(scene without HUD) -> Synth(target) -> Advance().
#pragma once

#include <algorithm>
#include <cstdint>
#include <initializer_list>
#include <memory>

#include "plume_render_interface.h"
#include "title_shaders.h"

namespace r3plume {

class FrameGen {
 public:
  enum Pass { kLuma, kDown, kCut, kCutSum, kMatch, kSmooth, kSynth, kPassCount };

  // vs = FullVS, ps[kPassCount] in the order of Pass.
  bool Init(plume::RenderDevice* dev, ShaderCode vs, const ShaderCode (&ps)[kPassCount], plume::RenderFormat colorFormat,
            plume::RenderShaderFormat shaderFormat) {
    using namespace plume;
    device_ = dev;
    format_ = colorFormat;
    RenderDescriptorSetDesc sd(ranges_, kRanges);
    const RenderPushConstantRange pc(0, 0, 0, sizeof(Consts), RenderShaderStageFlag::PIXEL);
    RenderPipelineLayoutDesc ld;
    ld.descriptorSetDescs = &sd;
    ld.descriptorSetDescsCount = 1;
    ld.pushConstantRanges = &pc;
    ld.pushConstantRangesCount = 1;
    layout_ = dev->createPipelineLayout(ld);
    static const char* const kEntry[kPassCount] = {"LumaPS", "DownPS", "CutPS", "CutSumPS", "MatchPS", "SmoothPS", "SynthPS"};
    const RenderFormat out[kPassCount] = {kLumaFmt, kLumaFmt, kFlowFmt, kFlowFmt, kFlowFmt, kFlowFmt, colorFormat};
    vs_ = dev->createShader(vs.data, vs.size, "FullVS", shaderFormat);
    for (int i = 0; i < kPassCount; ++i) {
      ps_[i] = dev->createShader(ps[i].data, ps[i].size, kEntry[i], shaderFormat);
      RenderGraphicsPipelineDesc pd;
      pd.pipelineLayout = layout_.get();
      pd.vertexShader = vs_.get();
      pd.pixelShader = ps_[i].get();
      pd.renderTargetFormat[0] = out[i];
      pd.renderTargetBlend[0] = RenderBlendDesc::Copy();
      pd.renderTargetCount = 1;
      pd.primitiveTopology = RenderPrimitiveTopology::TRIANGLE_LIST;
      pd.cullMode = RenderCullMode::NONE;
      pipe_[i] = dev->createGraphicsPipeline(pd);
      if (!pipe_[i]) return false;
    }
    RenderSamplerDesc lin;
    lin.minFilter = lin.magFilter = RenderFilter::LINEAR;
    lin.mipmapMode = RenderMipmapMode::NEAREST;
    lin.addressU = lin.addressV = lin.addressW = RenderTextureAddressMode::CLAMP;
    sampler_ = dev->createSampler(lin);
    ok_ = layout_ && sampler_;
    return ok_;
  }

  bool Ok() const { return ok_; }
  void Release() {
    for (auto& s : sets_) s.reset();
    for (auto& r : rt_) r = {};
    w_ = h_ = 0;
    valid_ = 0;
  }
  void Reset() { valid_ = 0; }  // continuity lost (movie, loading screen, new resolution)
  bool Ready() const { return ok_ && valid_ >= 2; }  // two consecutive frames are there

  // Copy of the scene without the HUD. The scene target returns to COLOR_WRITE; the caller sets the framebuffer.
  void Capture(plume::RenderCommandList* list, plume::RenderTexture* scene, uint32_t w, uint32_t h) {
    using namespace plume;
    if (!ok_) return;
    if (w != w_ || h != h_) Create(w, h);
    RenderTexture* dst = rt_[kHist0 + cur_].tex.get();
    list->barriers(RenderBarrierStage::COPY, RenderTextureBarrier(scene, RenderTextureLayout::COPY_SOURCE));
    list->barriers(RenderBarrierStage::COPY, RenderTextureBarrier(dst, RenderTextureLayout::COPY_DEST));
    list->copyTexture(dst, scene);
    list->barriers(RenderBarrierStage::GRAPHICS, RenderTextureBarrier(dst, RenderTextureLayout::SHADER_READ));
    list->barriers(RenderBarrierStage::GRAPHICS, RenderTextureBarrier(scene, RenderTextureLayout::COLOR_WRITE));
    valid_ = std::min(valid_ + 1, 2);
  }

  // The picture halfway between the previous and the current frame -> target (all of it, state COLOR_WRITE).
  void Synth(plume::RenderCommandList* list, plume::RenderFramebuffer* target) {
    using namespace plume;
    if (!Ready()) return;
    const uint32_t o = cur_;  // the current one is in kHist0 + o, the previous one in the other
    list->setGraphicsPipelineLayout(layout_.get());
    auto run = [&](int step, Pass p, uint32_t set, uint32_t dst) {
      Target& t = rt_[dst];
      list->barriers(RenderBarrierStage::GRAPHICS, RenderTextureBarrier(t.tex.get(), RenderTextureLayout::COLOR_WRITE));
      list->setFramebuffer(t.fb.get());
      Draw(list, step, p, set, t.w, t.h);
      list->barriers(RenderBarrierStage::GRAPHICS, RenderTextureBarrier(t.tex.get(), RenderTextureLayout::SHADER_READ));
    };
    run(0, kLuma, sLuma0 + o, kL2);
    run(1, kDown, sDown4, kL4);
    run(2, kDown, sDown8, kL8);
    run(3, kCut, sCut, kCutRt);
    run(4, kCutSum, sCutSum, kCutOne);
    run(5, kMatch, sM8, kF8);
    run(6, kMatch, sM8, kB8);
    run(7, kMatch, sMF4, kF4);
    run(8, kMatch, sMB4, kB4);
    run(9, kMatch, sMF2, kF2);
    run(10, kMatch, sMB2, kB2);
    run(11, kSmooth, sSF, kFs);
    run(11, kSmooth, sSB, kBs);
    list->setFramebuffer(target);
    Draw(list, 12, kSynth, sSynth0 + o, w_, h_);
  }

  void Advance() { cur_ ^= 1; }

 private:
  static constexpr plume::RenderFormat kLumaFmt = plume::RenderFormat::R8G8_UNORM;
  static constexpr plume::RenderFormat kFlowFmt = plume::RenderFormat::R16G16_FLOAT;
  enum Rt { kHist0, kHist1, kL2, kL4, kL8, kCutRt, kCutOne, kF8, kB8, kF4, kB4, kF2, kB2, kFs, kBs, kRtCount };
  enum SetId { sLuma0, sLuma1, sDown4, sDown8, sCut, sCutSum, sM8, sMF4, sMB4, sMF2, sMB2, sSF, sSB, sSynth0, sSynth1, kSetCount };
  struct Target {
    std::unique_ptr<plume::RenderTexture> tex;
    std::unique_ptr<plume::RenderFramebuffer> fb;
    uint32_t w = 0, h = 0;
  };

  struct Consts {  // as R3FgConsts in the shader
    float v[12];
  };

  void Draw(plume::RenderCommandList* list, int step, Pass p, uint32_t set, uint32_t w, uint32_t h) {
    list->setViewports(plume::RenderViewport(0.0f, 0.0f, float(w), float(h)));
    list->setScissors(plume::RenderRect(0, 0, int32_t(w), int32_t(h)));
    list->setPipeline(pipe_[p].get());
    list->setGraphicsPipelineLayout(layout_.get());
    list->setGraphicsDescriptorSet(sets_[set].get(), 0);
    list->setGraphicsPushConstants(0, consts_[step].v);
    list->drawInstanced(3, 1, 0, 0);
  }

  void Create(uint32_t w, uint32_t h) {
    using namespace plume;
    Release();
    w_ = w;
    h_ = h;
    const uint32_t div = w >= 2560 ? 4 : 2;  // large picture: motion on a smaller pyramid, composed at full size
    auto half = [](uint32_t v) { return std::max(1u, (v + 1) / 2); };
    const uint32_t w2 = (w + div - 1) / div, h2 = (h + div - 1) / div, w4 = half(w2), h4 = half(h2), w8 = half(w4), h8 = half(h4);
    auto mk = [&](Rt id, uint32_t tw, uint32_t th, RenderFormat f) {
      Target& t = rt_[id];
      t.w = tw;
      t.h = th;
      t.tex = device_->createTexture(RenderTextureDesc::ColorTarget(tw, th, f));
      const RenderTexture* c = t.tex.get();
      RenderFramebufferDesc d;
      d.colorAttachments = &c;
      d.colorAttachmentsCount = 1;
      t.fb = device_->createFramebuffer(d);
    };
    mk(kHist0, w, h, format_);
    mk(kHist1, w, h, format_);
    mk(kL2, w2, h2, kLumaFmt);
    mk(kL4, w4, h4, kLumaFmt);
    mk(kL8, w8, h8, kLumaFmt);
    mk(kCutRt, 16, 9, kFlowFmt);
    mk(kCutOne, 1, 1, kFlowFmt);
    for (Rt id : {kF8, kB8}) mk(id, half(w8), half(h8), kFlowFmt);
    for (Rt id : {kF4, kB4}) mk(id, half(w4), half(h4), kFlowFmt);
    for (Rt id : {kF2, kB2, kFs, kBs}) mk(id, half(w2), half(h2), kFlowFmt);

    auto set = [&](SetId id, std::initializer_list<Rt> tex) {
      sets_[id] = device_->createDescriptorSet(RenderDescriptorSetDesc(ranges_, kRanges));
      uint32_t i = 0;
      for (Rt t : tex) sets_[id]->setTexture(i++, rt_[t].tex.get(), RenderTextureLayout::SHADER_READ);
      for (; i < 5; ++i) sets_[id]->setTexture(i, rt_[*tex.begin()].tex.get(), RenderTextureLayout::SHADER_READ);
      sets_[id]->setSampler(5, sampler_.get());
    };
    set(sLuma0, {kHist1, kHist0});  // current = 0
    set(sLuma1, {kHist0, kHist1});
    set(sDown4, {kL2});
    set(sDown8, {kL4});
    set(sCut, {kL8});
    set(sCutSum, {kCutRt});
    set(sM8, {kL8});
    set(sMF4, {kL4, kF8});
    set(sMB4, {kL4, kB8});
    set(sMF2, {kL2, kF4});
    set(sMB2, {kL2, kB4});
    set(sSF, {kF2});
    set(sSB, {kB2});
    set(sSynth0, {kHist1, kHist0, kFs, kBs, kCutOne});
    set(sSynth1, {kHist0, kHist1, kFs, kBs, kCutOne});

    auto put = [&](int step, uint32_t dw, uint32_t dh, uint32_t sw, uint32_t sh, float a, float b = 0, float c = 0) {
      consts_[step] = {{float(dw), float(dh), 1.0f / dw, 1.0f / dh, float(sw), float(sh), 1.0f / sw, 1.0f / sh, a, b, c, 0}};
    };
    const float r = w > 1920 && w <= 2560 ? 5.0f : 4.0f;
    put(0, w2, h2, w, h, div == 4 ? 1.0f : 0.0f);
    put(1, w4, h4, w2, h2, 0);
    put(2, w8, h8, w4, h4, 0);
    put(3, 16, 9, w8, h8, 0);
    put(4, 1, 1, 16, 9, 0);
    put(5, half(w8), half(h8), w8, h8, r, 0, 0);
    put(6, half(w8), half(h8), w8, h8, r, 0, 1);
    put(7, half(w4), half(h4), w4, h4, 2, 1, 0);
    put(8, half(w4), half(h4), w4, h4, 2, 1, 1);
    put(9, half(w2), half(h2), w2, h2, 2, 1, 0);
    put(10, half(w2), half(h2), w2, h2, 2, 1, 1);
    put(11, half(w2), half(h2), half(w2), half(h2), 0);
    put(12, w, h, w, h, float(div));
  }

  // One range per texture t0-t4: a range with count 5 would be one array in Vulkan, not five textures.
  using Range = plume::RenderDescriptorRange;
  using RangeType = plume::RenderDescriptorRangeType;
  static constexpr uint32_t kRanges = 6;
  Range ranges_[kRanges] = {Range(RangeType::TEXTURE, 0, 1), Range(RangeType::TEXTURE, 1, 1), Range(RangeType::TEXTURE, 2, 1),
                            Range(RangeType::TEXTURE, 3, 1), Range(RangeType::TEXTURE, 4, 1), Range(RangeType::SAMPLER, 5, 1)};
  plume::RenderDevice* device_ = nullptr;
  plume::RenderFormat format_ = plume::RenderFormat::UNKNOWN;
  std::unique_ptr<plume::RenderPipelineLayout> layout_;
  std::unique_ptr<plume::RenderShader> vs_, ps_[kPassCount];
  std::unique_ptr<plume::RenderPipeline> pipe_[kPassCount];
  std::unique_ptr<plume::RenderSampler> sampler_;
  Consts consts_[13];
  Target rt_[kRtCount];
  std::unique_ptr<plume::RenderDescriptorSet> sets_[kSetCount];
  uint32_t w_ = 0, h_ = 0, cur_ = 0;
  int valid_ = 0;
  bool ok_ = false;
};

}  // namespace r3plume
