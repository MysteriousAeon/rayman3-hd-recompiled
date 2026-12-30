// Ambient occlusion for the native renderer: XeGTAO (third_party/xegtao) as compute passes (r3_gtao.hlsl), applied to
// the scene in one pixel pass. This class only knows the interface of Plume. It creates its pipelines and textures at the
// first Run, so the option costs nothing while it is off.
#pragma once

#include <cmath>
#include <cstdint>
#include <memory>

#include "gpu_backend.h"
#include "plume_render_interface.h"
#include "title_shaders.h"

namespace r3plume {

// What the passes need to know about the camera. The title only has the product world * view * projection (matMVP), but
// for a world matrix without scale it can be taken apart: the fourth row is the unit view direction, and the lengths of
// the first two rows are the scales of the projection.
struct SceneCamera {
  double px = 0, py = 0;  // cot of half the field of view, horizontal / vertical (with the 16:10 correction)
  double za = 0, zb = 0;  // depth buffer = za + zb / view depth

  // m = the 16 floats of matMVP. False if it is not such a matrix (2D, movies, scaled objects).
  bool FromMvp(const float* m) {
    auto dot = [&](int a, int b) {
      double s = 0;
      for (int i = 0; i < 3; ++i) s += double(m[4 * a + i]) * m[4 * b + i];
      return s;
    };
    const double ww = dot(3, 3);
    if (!(std::abs(ww - 1.0) < 2e-3)) return false;
    px = std::sqrt(dot(0, 0));
    py = std::sqrt(dot(1, 1));
    if (!(px > 0.1 && px < 20 && py > 0.1 && py < 20)) return false;
    if (std::abs(dot(0, 3)) > 2e-3 * px || std::abs(dot(1, 3)) > 2e-3 * py || std::abs(dot(0, 1)) > 2e-3 * px * py) return false;
    za = dot(2, 3) / ww;
    zb = m[11] - za * m[15];
    return za > 1.0 && za < 1.1 && zb < -1e-3;
  }
  bool Matches(const SceneCamera& o) const {
    return std::abs(px - o.px) < 2e-3 * px && std::abs(py - o.py) < 2e-3 * py && std::abs(zb - o.zb) < 1e-2 * std::abs(zb);
  }
};

class AmbientOcclusion {
 public:
  enum Pass { kDepth, kMedium, kHigh, kBlur0, kBlur1, kBlur2, kBlur3, kPassCount };
  struct Shaders {
    ShaderCode cs[kPassCount];
    ShaderCode vs, ps;
  };
  struct View {
    SceneCamera camera;
    float x = 0, y = 0, w = 0, h = 0;  // picture in the scene target (pixels)
    float fog[3] = {};  // fogParam of the title: on, start, end
    float glass[3] = {};  // Batch::glass
  };

  void Setup(plume::RenderDevice* dev, const Shaders& shaders, plume::RenderFormat colorFormat,
             plume::RenderFormat depthFormat, plume::RenderShaderFormat shaderFormat, const GpuBackend* gpu) {
    gpu_ = gpu;
    device_ = dev;
    shaders_ = shaders;
    colorFormat_ = colorFormat;
    depthFormat_ = depthFormat;
    shaderFormat_ = shaderFormat;
  }

  // Before the scene targets are recreated.
  void Release() {
    for (auto& s : sets_) s.reset();
    depthView_.reset();
    for (auto& v : mipView_) v.reset();
    depth_.reset();
    edges_.reset();
    for (auto& t : term_) t.reset();
    w_ = h_ = 0;
  }

  // `depth` is in DEPTH_WRITE and comes back to it. `target` = the scene in COLOR_WRITE; without `characters` also with
  // `depth` as read-only depth and stencil, because the title marks its characters there. They darken their surroundings
  // in any case. Changes pipelines, descriptor sets, framebuffer, viewport and scissor. quality 1-2, strength 1 = as
  // computed.
  bool Run(plume::RenderCommandList* list, plume::RenderTexture* depth, const plume::RenderTextureView* depthSrv,
           plume::RenderFramebuffer* target, uint32_t w, uint32_t h, const View& view, int quality, float strength,
           bool characters) {
    using namespace plume;
    if (failed_ || !device_ || !(view.w > 0 && view.h > 0)) return false;
    if (!ready_ && !CreatePipelines()) {
      failed_ = true;
      return false;
    }
    if (w != w_ || h != h_) Create(w, h, depth, depthSrv);

    const Consts c = Constants(view, strength);
    const RenderBarrierStages cs = RenderBarrierStage::COMPUTE, ps = RenderBarrierStage::GRAPHICS;
    auto state = [&](RenderBarrierStages stage, RenderTexture* t, RenderTextureLayout l) {
      list->barriers(stage, RenderTextureBarrier(t, l));
    };
    auto run = [&](Pass p, SetId set) {
      list->setPipeline(pipe_[p].get());
      list->setComputeDescriptorSet(sets_[set].get(), 0);
      list->dispatch((w + 7) / 8, (h + 7) / 8, 1);
    };
    list->setComputePipelineLayout(layout_.get());
    list->setComputePushConstants(0, &c);

    state(cs, depth, RenderTextureLayout::DEPTH_READ);
    state(cs, depth_.get(), RenderTextureLayout::GENERAL);
    list->setPipeline(pipe_[kDepth].get());
    list->setComputeDescriptorSet(sets_[sDepth].get(), 0);
    list->dispatch((w + 15) / 16, (h + 15) / 16, 1);

    state(cs, depth_.get(), RenderTextureLayout::SHADER_READ);
    state(cs, edges_.get(), RenderTextureLayout::GENERAL);  // XeGTAO writes it for its own denoiser; not read here
    state(cs, term_[0].get(), RenderTextureLayout::GENERAL);
    run(quality <= 1 ? kMedium : kHigh, sMain);

    for (int i = 0; i < 4; ++i) {  // term 0 -> 1 -> 0 -> 1 -> 0
      state(cs, term_[i & 1].get(), RenderTextureLayout::SHADER_READ);
      state(cs, term_[~i & 1].get(), RenderTextureLayout::GENERAL);
      run(Pass(kBlur0 + i), i & 1 ? sBlur1 : sBlur0);
    }

    state(ps, term_[0].get(), RenderTextureLayout::SHADER_READ);
    state(ps, depth_.get(), RenderTextureLayout::SHADER_READ);
    list->setFramebuffer(target);
    list->setViewports(RenderViewport(0.0f, 0.0f, float(w), float(h)));
    list->setScissors(RenderRect(int32_t(view.x), int32_t(view.y), int32_t(std::ceil(view.x + view.w)), int32_t(std::ceil(view.y + view.h))));
    list->setGraphicsPipelineLayout(applyLayout_.get());
    list->setPipeline(applyPipe_[characters].get());
    list->setGraphicsDescriptorSet(sets_[sApply].get(), 0);
    list->setGraphicsPushConstants(0, &c);
    list->drawInstanced(3, 1, 0, 0);
    state(ps, depth, RenderTextureLayout::DEPTH_WRITE);
    return true;
  }

 private:
  static constexpr uint32_t kMips = 5;
  // In units of the title (Rayman is about 2 high). Smaller: thin dark lines along the edges; larger: whole walls darken.
  static constexpr float kRadius = 2.5f;
  // The scene has the gamma of the display. An exponent of 1 / 2.2 would be the same light as in linear space, 1 is what
  // most games of that time did; 0.8 is chosen by eye.
  static constexpr float kExponent = 0.8f;
  enum SetId { sDepth, sMain, sBlur0, sBlur1, sApply, kSetCount };

  struct Consts {  // as cbuffer R3Gtao: GTAOConstants of XeGTAO.h, then our own
    int32_t size[2];
    float pixel[2];
    float depthUnpack[2], tanHalfFov[2];
    float ndcMul[2], ndcAdd[2];
    float ndcMulPixel[2], radius, falloff;
    float radiusMul, pad0, power, blurBeta;
    float samplePower, thinOccluder, mipOffset;
    int32_t noise;
    float fog[4];
    float apply[4];
  };
  static_assert(sizeof(Consts) == 128);

  Consts Constants(const View& v, float strength) const {
    Consts c{};
    const float tx = float(1.0 / v.camera.px), ty = float(1.0 / v.camera.py);
    c.size[0] = int32_t(w_);
    c.size[1] = int32_t(h_);
    c.pixel[0] = 1.0f / float(w_);
    c.pixel[1] = 1.0f / float(h_);
    c.depthUnpack[0] = float(-v.camera.zb);
    c.depthUnpack[1] = float(v.camera.za);
    c.tanHalfFov[0] = tx;
    c.tanHalfFov[1] = ty;
    // From the position in the target (0-1) to the view ray; the picture may be only a part of the target.
    c.ndcMul[0] = 2.0f * tx * float(w_) / v.w;
    c.ndcMul[1] = -2.0f * ty * float(h_) / v.h;
    c.ndcAdd[0] = -tx - 2.0f * tx * v.x / v.w;
    c.ndcAdd[1] = ty + 2.0f * ty * v.y / v.h;
    c.ndcMulPixel[0] = c.ndcMul[0] * c.pixel[0];
    c.ndcMulPixel[1] = c.ndcMul[1] * c.pixel[1];
    c.radius = kRadius;
    c.falloff = 0.615f;  // these are the defaults of XeGTAO
    c.radiusMul = 1.457f;
    c.power = 2.2f;
    c.blurBeta = 1.2f;  // only for XeGTAO_Denoise
    c.samplePower = 2.0f;
    c.mipOffset = 3.3f;
    for (int i = 0; i < 3; ++i) c.fog[i] = v.fog[i];
    c.apply[0] = kExponent * strength;
    // Batch::glass for the number of a pixel (its center is half a pixel further) instead of clip space.
    const double gx = v.glass[0], gy = v.glass[1];
    c.apply[1] = float(gx * 2.0 / v.w);
    c.apply[2] = float(-gy * 2.0 / v.h);
    c.apply[3] = float(v.glass[2] + gx * (2.0 * (0.5 - v.x) / v.w - 1.0) + gy * (1.0 - 2.0 * (0.5 - v.y) / v.h));
    return c;
  }

  bool CreatePipelines() {
    using namespace plume;
    {
      RenderDescriptorSetDesc sd(ranges_, kRanges);
      const RenderPushConstantRange pc(0, 0, 0, sizeof(Consts), RenderShaderStageFlag::COMPUTE);
      RenderPipelineLayoutDesc ld;
      ld.descriptorSetDescs = &sd;
      ld.descriptorSetDescsCount = 1;
      ld.pushConstantRanges = &pc;
      ld.pushConstantRangesCount = 1;
      layout_ = device_->createPipelineLayout(ld);
      RenderDescriptorSetDesc ad(ranges_, 2);
      const RenderPushConstantRange apc(0, 0, 0, sizeof(Consts), RenderShaderStageFlag::PIXEL);
      ld.descriptorSetDescs = &ad;
      ld.pushConstantRanges = &apc;
      applyLayout_ = device_->createPipelineLayout(ld);
    }
    if (!layout_ || !applyLayout_) return false;
    static const char* const kEntry[kPassCount] = {"DepthCS", "MainMediumCS", "MainHighCS", "Blur0CS",
                                                   "Blur1CS",  "Blur2CS",      "Blur3CS"};
    for (int i = 0; i < kPassCount; ++i) {
      cs_[i] = device_->createShader(shaders_.cs[i].data, shaders_.cs[i].size, kEntry[i], shaderFormat_);
      pipe_[i] = device_->createComputePipeline(RenderComputePipelineDesc(layout_.get(), cs_[i].get(), 8, 8, 1));
      if (!gpu_->Valid(pipe_[i].get())) return false;
    }
    vs_ = device_->createShader(shaders_.vs.data, shaders_.vs.size, "ApplyVS", shaderFormat_);
    ps_ = device_->createShader(shaders_.ps.data, shaders_.ps.size, "ApplyPS", shaderFormat_);
    RenderGraphicsPipelineDesc pd;
    pd.pipelineLayout = applyLayout_.get();
    pd.vertexShader = vs_.get();
    pd.pixelShader = ps_.get();
    pd.renderTargetFormat[0] = colorFormat_;
    pd.renderTargetBlend[0].blendEnabled = true;  // scene * factor, alpha stays
    pd.renderTargetBlend[0].srcBlend = RenderBlend::ZERO;
    pd.renderTargetBlend[0].dstBlend = RenderBlend::SRC_COLOR;
    pd.renderTargetBlend[0].blendOp = RenderBlendOperation::ADD;
    pd.renderTargetBlend[0].srcBlendAlpha = RenderBlend::ZERO;
    pd.renderTargetBlend[0].dstBlendAlpha = RenderBlend::ONE;
    pd.renderTargetBlend[0].blendOpAlpha = RenderBlendOperation::ADD;
    pd.renderTargetCount = 1;
    pd.primitiveTopology = RenderPrimitiveTopology::TRIANGLE_LIST;
    pd.cullMode = RenderCullMode::NONE;
    applyPipe_[1] = device_->createGraphicsPipeline(pd);
    // Only where the stencil is 0, as the title's shadow pass. The radius is larger than Rayman, so the occlusion darkened
    // all of him instead of his folds, and it takes the gaps between his hands, feet and body for creases.
    pd.depthTargetFormat = depthFormat_;
    pd.stencilEnabled = true;
    pd.stencilReadMask = 0xFF;
    pd.stencilWriteMask = 0;
    pd.stencilReference = 0;
    pd.stencilFrontFace.compareFunction = RenderComparisonFunction::EQUAL;
    pd.stencilBackFace = pd.stencilFrontFace;
    applyPipe_[0] = device_->createGraphicsPipeline(pd);
    RenderSamplerDesc pt;
    pt.minFilter = pt.magFilter = RenderFilter::NEAREST;
    pt.mipmapMode = RenderMipmapMode::NEAREST;
    pt.addressU = pt.addressV = pt.addressW = RenderTextureAddressMode::CLAMP;
    sampler_ = device_->createSampler(pt);
    ready_ = gpu_->Valid(applyPipe_[0].get()) && gpu_->Valid(applyPipe_[1].get()) && sampler_;
    return ready_;
  }

  void Create(uint32_t w, uint32_t h, plume::RenderTexture* depth, const plume::RenderTextureView* depthSrv) {
    using namespace plume;
    Release();
    w_ = w;
    h_ = h;
    const RenderTextureFlags uav = RenderTextureFlag::STORAGE | RenderTextureFlag::UNORDERED_ACCESS;
    depth_ = device_->createTexture(RenderTextureDesc::Texture2D(w, h, kMips, RenderFormat::R32_FLOAT, uav));
    edges_ = device_->createTexture(RenderTextureDesc::Texture2D(w, h, 1, RenderFormat::R8_UNORM, uav));
    for (auto& t : term_) t = device_->createTexture(RenderTextureDesc::Texture2D(w, h, 1, RenderFormat::R8_UINT, uav));
    depthView_ = depth_->createTextureView(RenderTextureViewDesc::Texture2D(RenderFormat::R32_FLOAT));
    for (uint32_t i = 0; i < kMips; ++i) {
      RenderTextureViewDesc vd = RenderTextureViewDesc::Texture2D(RenderFormat::R32_FLOAT);
      vd.mipSlice = i;
      vd.mipLevels = 1;
      mipView_[i] = depth_->createTextureView(vd);
    }
    constexpr RenderTextureLayout kRead = RenderTextureLayout::SHADER_READ, kWrite = RenderTextureLayout::GENERAL;
    // Every slot gets a valid descriptor; a pass only uses those that it declares.
    auto set = [&](SetId id) {
      sets_[id] = device_->createDescriptorSet(RenderDescriptorSetDesc(ranges_, kRanges));
      sets_[id]->setTexture(0, depth_.get(), kRead, depthView_.get());
      sets_[id]->setTexture(1, depth_.get(), kRead, depthView_.get());
      for (uint32_t i = 0; i < kMips; ++i) sets_[id]->setTexture(2 + i, depth_.get(), kWrite, mipView_[i].get());
      sets_[id]->setSampler(2 + kMips, sampler_.get());
      return sets_[id].get();
    };
    set(sDepth)->setTexture(0, depth, RenderTextureLayout::DEPTH_READ, depthSrv);
    RenderDescriptorSet* m = set(sMain);
    m->setTexture(2, term_[0].get(), kWrite);
    m->setTexture(3, edges_.get(), kWrite);
    for (int i = 0; i < 2; ++i) {
      RenderDescriptorSet* d = set(i ? sBlur1 : sBlur0);
      d->setTexture(0, term_[i].get(), kRead);
      d->setTexture(2, term_[i ^ 1].get(), kWrite);
    }
    sets_[sApply] = device_->createDescriptorSet(RenderDescriptorSetDesc(ranges_, 2));
    sets_[sApply]->setTexture(0, term_[0].get(), kRead);
    sets_[sApply]->setTexture(1, depth_.get(), kRead, depthView_.get());
  }

  // t0, t1, u2-u6, s7: one range per binding, and no number twice (Vulkan has one space for all types).
  using Range = plume::RenderDescriptorRange;
  using RangeType = plume::RenderDescriptorRangeType;
  static constexpr uint32_t kRanges = 2 + kMips + 1;
  Range ranges_[kRanges] = {Range(RangeType::TEXTURE, 0, 1),            Range(RangeType::TEXTURE, 1, 1),
                            Range(RangeType::READ_WRITE_TEXTURE, 2, 1), Range(RangeType::READ_WRITE_TEXTURE, 3, 1),
                            Range(RangeType::READ_WRITE_TEXTURE, 4, 1), Range(RangeType::READ_WRITE_TEXTURE, 5, 1),
                            Range(RangeType::READ_WRITE_TEXTURE, 6, 1), Range(RangeType::SAMPLER, 7, 1)};
  plume::RenderDevice* device_ = nullptr;
  Shaders shaders_{};
  const GpuBackend* gpu_ = nullptr;
  plume::RenderFormat colorFormat_ = plume::RenderFormat::UNKNOWN, depthFormat_ = plume::RenderFormat::UNKNOWN;
  plume::RenderShaderFormat shaderFormat_ = plume::RenderShaderFormat::UNKNOWN;
  std::unique_ptr<plume::RenderPipelineLayout> layout_, applyLayout_;
  std::unique_ptr<plume::RenderShader> cs_[kPassCount], vs_, ps_;
  std::unique_ptr<plume::RenderPipeline> pipe_[kPassCount], applyPipe_[2];
  std::unique_ptr<plume::RenderSampler> sampler_;
  std::unique_ptr<plume::RenderTexture> depth_, edges_, term_[2];
  std::unique_ptr<plume::RenderTextureView> depthView_, mipView_[kMips];
  std::unique_ptr<plume::RenderDescriptorSet> sets_[kSetCount];
  uint32_t w_ = 0, h_ = 0;
  bool ready_ = false, failed_ = false;
};

}  // namespace r3plume
