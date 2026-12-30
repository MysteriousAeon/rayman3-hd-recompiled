// See baked_occlusion.h.
#include "baked_occlusion.h"

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <thread>

#include "platform.h"

namespace r3plume {
namespace {

using Matrix = std::array<double, 16>;  // rows

Matrix Multiply(const Matrix& a, const Matrix& b) {
  Matrix r{};
  for (int i = 0; i < 4; ++i)
    for (int j = 0; j < 4; ++j)
      for (int k = 0; k < 4; ++k) r[4 * i + j] += a[4 * i + k] * b[4 * k + j];
  return r;
}

// Inverse of the 3x3 part of m given by the rows r0, r1, r2 (with stride 4).
bool Invert3(const double* r0, const double* r1, const double* r2, double (&out)[9]) {
  const double c0 = r1[1] * r2[2] - r1[2] * r2[1], c1 = r1[2] * r2[0] - r1[0] * r2[2], c2 = r1[0] * r2[1] - r1[1] * r2[0];
  const double det = r0[0] * c0 + r0[1] * c1 + r0[2] * c2;
  if (!(std::abs(det) > 1e-12)) return false;
  const double d = 1.0 / det;
  out[0] = c0 * d;
  out[1] = (r0[2] * r2[1] - r0[1] * r2[2]) * d;
  out[2] = (r0[1] * r1[2] - r0[2] * r1[1]) * d;
  out[3] = c1 * d;
  out[4] = (r0[0] * r2[2] - r0[2] * r2[0]) * d;
  out[5] = (r0[2] * r1[0] - r0[0] * r1[2]) * d;
  out[6] = c2 * d;
  out[7] = (r0[1] * r2[0] - r0[0] * r2[1]) * d;
  out[8] = (r0[0] * r1[1] - r0[1] * r1[0]) * d;
  return true;
}

Matrix World(const LevelObject& o) {
  Matrix w{};
  for (int i = 0; i < 12; ++i) w[i] = o.world[i];
  w[15] = 1;
  return w;
}

// matMVP * inverse(world)
bool WithoutWorld(const Matrix& mvp, const LevelObject& o, Matrix& out) {
  const Matrix w = World(o);
  double r[9];
  if (!Invert3(&w[0], &w[4], &w[8], r)) return false;
  Matrix inverse{};
  for (int i = 0; i < 3; ++i) {
    for (int j = 0; j < 3; ++j) inverse[4 * i + j] = r[3 * i + j];
    inverse[4 * i + 3] = -(r[3 * i] * w[3] + r[3 * i + 1] * w[7] + r[3 * i + 2] * w[11]);
  }
  inverse[15] = 1;
  out = Multiply(mvp, inverse);
  return true;
}

// How far the first triangle of an element is from its place in the level file, in units of the title.
double Offset(const Matrix& mvp, const Matrix& viewProjection, const LevelObject& o, const LevelGeometry::Element& e) {
  const Matrix expected = Multiply(viewProjection, World(o));
  double worst = 0;
  for (int v = 0; v < 3; ++v) {
    const double p[4] = {e.first[3 * v], e.first[3 * v + 1], e.first[3 * v + 2], 1};
    for (const int row : {0, 1, 3}) {  // x, y (scaled by about 1-2) and view depth
      double d = 0;
      for (int k = 0; k < 4; ++k) d += (mvp[4 * row + k] - expected[4 * row + k]) * p[k];
      worst = std::max(worst, std::abs(d));
    }
  }
  return worst;
}
constexpr double kSamePlace = 0.15;
constexpr double kMoved = 1.0;  // planks of a bridge give way under Rayman and come back: they do not count as moving

}  // namespace

void BakedOcclusion::Setup(plume::RenderDevice* device, ShaderCode vs, ShaderCode ps, ShaderCode rays,
                           plume::RenderFormat colorFormat, plume::RenderShaderFormat shaderFormat, const GpuBackend* gpu,
                           LogFn log, std::filesystem::path game, std::filesystem::path cache) {
  device_ = device;
  vsBlob_ = vs;
  psBlob_ = ps;
  raysBlob_ = rays;
  colorFormat_ = colorFormat;
  shaderFormat_ = shaderFormat;
  gpu_ = gpu;
  log_ = log;
  game_ = std::move(game);
  cache_ = std::move(cache);
}

// ---- background ---------------------------------------------------------------------------------------------

void BakedOcclusion::Work(std::shared_ptr<Job> job) {
  const auto prepare = [] { platform::SetThreadPriority(platform::Priority::kLowest); };  // the game comes first
  prepare();
  char text[256];
  auto started = Clock::now();
  const auto ms = [&] {
    const auto now = Clock::now();
    const double d = std::chrono::duration<double, std::milli>(now - started).count();
    started = now;
    return d;
  };
  if (!job->geometry) {
    auto g = std::make_shared<LevelGeometry>();
    if (!ReadLevelGeometry(job->game, job->level, *g)) {
      job->note = "baked occlusion: no geometry for level " + job->level;
      job->done = true;
      return;
    }
    job->geometry = std::move(g);
  }
  job->geometryReady = true;
  const double readMs = ms();
  const LevelGeometry& g = *job->geometry;
  const std::filesystem::path file = job->cache / (job->level + ".r3ao");
  if (job->moving.empty() && LoadBakedAo(file, g.source, job->result) && job->result.moving.size() == g.objects.size()) {
    std::snprintf(text, sizeof text, "baked occlusion: %s loaded, %zu bricks, geometry %.0f ms, file %.0f ms", job->level.c_str(),
                  job->result.keys.size(), readMs, ms());
  } else {
    const unsigned threads = std::max(1u, std::thread::hardware_concurrency() / 2);
    bool traced = false;
    if (!BakeOcclusion(g, job->moving, threads, prepare, job->cancel, job->result, job->tracer.get(), job->gentle, &traced))
      return;  // cancelled
    const double bakeMs = ms();
    const bool saved = SaveBakedAo(file, g.source, job->result);
    std::snprintf(text, sizeof text,
                  "baked occlusion: %s baked in %.0f ms on %s%u threads, geometry %.0f ms, %zu bricks (%.0f MB), %d moving objects, %s",
                  job->level.c_str(), bakeMs, traced ? "the graphics card and " : "", threads, readMs, job->result.keys.size(),
                  double(job->result.texels.size()) / 1048576.0,
                  int(std::count(job->result.moving.begin(), job->result.moving.end(), uint8_t(1))), saved ? "saved" : "NOT SAVED");
  }
  job->note = text;
  job->done = true;
}

void BakedOcclusion::Start(const std::string& level, std::shared_ptr<const LevelGeometry> geometry, std::vector<uint8_t> moving) {
  if (job_) job_->cancel = true;
  if (!tracerTried_) {
    tracerTried_ = true;
    const char* cpu = std::getenv("R3HD_NATIVE_BAKE_CPU");  // 1: the processor traces the rays, for comparisons
    if (!cpu || *cpu != '1') tracer_ = GpuOcclusionTracer::Create(device_, raysBlob_, shaderFormat_, gpu_);
  }
  job_ = std::make_shared<Job>();
  job_->tracer = tracer_;
  job_->gentle = ready_;
  job_->level = level;
  job_->game = game_;
  job_->cache = cache_;
  job_->geometry = std::move(geometry);
  job_->moving = std::move(moving);
  static auto* bakeThreads = new std::vector<std::thread>();  // avoid std::thread::detach() (throws on Switch/libnx)
  bakeThreads->emplace_back(Work, job_);
}

void BakedOcclusion::TakeGeometry(std::shared_ptr<const LevelGeometry> geometry) {
  geometry_ = std::move(geometry);
  meshes_.clear();
  for (uint32_t i = 0; i < uint32_t(geometry_->elements.size()); ++i) meshes_[geometry_->elements[i].key].push_back(i);
  moving_.assign(geometry_->objects.size(), 0);
  casts_.assign(geometry_->objects.size(), 0);
  for (const auto& e : geometry_->elements)
    for (uint32_t i = e.firstTriangle; i < e.firstTriangle + e.triangles; ++i) casts_[e.object] |= geometry_->occluder[i];
}

void BakedOcclusion::NextFrame() {
  std::erase_if(retired_, [](Retired& r) { return --r.frames < 0; });
}

void BakedOcclusion::Stop() {
  if (level_.empty() && !job_) return;
  if (job_) job_->cancel = true;
  job_.reset();
  level_.clear();
  geometry_.reset();
  meshes_.clear();
  incoming_ = {};
  uploading_ = ready_ = rebake_ = false;
  retired_.push_back({3, nullptr, std::move(grid_), std::move(set_)});
  retired_.push_back({3, nullptr, std::move(next_), nullptr});
  grid_ = {};
  next_ = {};
}

void BakedOcclusion::Update(const Frame& frame, plume::RenderCommandList* list) {
  // Nothing is shown yet for a new level: a few times 4 MB, so that all of it is there when the loading screen ends.
  for (int i = ready_ ? 1 : 4; i > 0 && uploading_; --i) Upload(list);
  const std::string level(frame.level, strnlen(frame.level, sizeof frame.level));
  std::string lower = level;
  for (char& c : lower) c = char(std::tolower(static_cast<unsigned char>(c)));  // the title writes it in different cases
  const bool plain = !lower.empty() && lower.find_first_not_of("abcdefghijklmnopqrstuvwxyz0123456789_") == std::string::npos;
  if (lower != level_) {
    Stop();
    if (!plain) return;
    level_ = lower;
    patience_ = std::chrono::seconds(2);
    startedAt_ = Clock::now();
    firstPicture_ = true;
    Start(level_, nullptr, {});
  }
  if (!job_ && geometry_ && rebake_ && Clock::now() - movingAt_ > patience_) {
    rebake_ = false;
    patience_ = std::min(patience_ * 2, std::chrono::seconds(60));  // a level with many doors is not baked again for each
    Start(level_, geometry_, moving_);  // once more without the objects that have moved; the old result stays until then
  }
  if (!job_) return;
  if (!geometry_ && job_->geometryReady) TakeGeometry(job_->geometry);
  if (!job_->done) return;
  if (log_ && !job_->note.empty()) log_(job_->note.c_str());
  if (geometry_ && job_->result.moving.size() == geometry_->objects.size()) {
    rebake_ = false;
    for (size_t i = 0; i < moving_.size(); ++i) {
      if (job_->result.moving[i]) moving_[i] = 1;
      else if (moving_[i] && casts_[i]) rebake_ = true;  // found while this result was being made
    }
    incoming_ = std::move(job_->result);
    uploading_ = true;
    uploaded_ = 0;
    if (next_.atlas) retired_.push_back({3, nullptr, std::move(next_), nullptr});
    next_ = {};
  }
  job_.reset();
}

// ---- camera -------------------------------------------------------------------------------------------------

void BakedOcclusion::MarkMoving(uint32_t object) {
  if (moving_[object]) return;
  moving_[object] = 1;
  if (!casts_[object]) return;  // a cone of light: not part of the result
  rebake_ = true;
  movingAt_ = Clock::now();
}

bool BakedOcclusion::FindView(const Frame& fr, size_t end, std::array<double, 16>& viewProjection) {
  if (!geometry_) return false;
  struct Known {
    Matrix mvp;
    const std::vector<uint32_t>* elements;
    size_t batch;
  };
  // Water and mirrors: the title draws the level twice, first as a reflection with a mirrored camera. Then it clears the
  // depth, so the depth belongs to the draws after the last clear, and their camera is the right one.
  size_t from = 0;
  static thread_local std::vector<Known> known;
  known.clear();
  for (size_t n = 0; n < fr.batches.size(); ++n) {
    const Batch& b = fr.batches[n];
    if (b.kind == 0 && !b.offscreen && b.clearDepth && n < end) from = n;
    if (!b.mesh || b.kind != 0 || b.offscreen || b.hud) continue;
    const auto it = meshes_.find(b.mesh);
    if (it == meshes_.end()) continue;
    float m[16];
    std::memcpy(m, fr.consts.data() + b.constOffset, sizeof m);
    Known k{{}, &it->second, n};
    for (int i = 0; i < 16; ++i) k.mvp[i] = m[i];
    known.push_back(k);
  }
  const auto element = [&](uint32_t i) -> const LevelGeometry::Element& { return geometry_->elements[i]; };
  const auto object = [&](uint32_t i) -> const LevelObject& { return geometry_->objects[geometry_->elements[i].object]; };

  // An object without a matrix of its own gives view * projection directly. Without one, the place that most of the first
  // objects agree on: a single one could be a door that has just opened.
  static thread_local std::vector<const Matrix*> cameras;  // of the whole frame, also those of reflections
  cameras.clear();
  bool found = false;
  for (const Known& k : known) {
    if (!std::all_of(k.elements->begin(), k.elements->end(), [&](uint32_t e) { return object(e).identity; })) continue;
    if (std::none_of(cameras.begin(), cameras.end(), [&](const Matrix* c) { return *c == k.mvp; })) cameras.push_back(&k.mvp);
    if (found || k.batch < from || k.batch >= end) continue;
    viewProjection = k.mvp;
    found = true;
  }
  if (!found) {
    int best = 1;  // at least two have to agree
    size_t first = 0;
    while (first < known.size() && known[first].batch < from) ++first;
    const size_t n = std::min<size_t>(known.size(), first + 16);
    for (size_t i = first; i < n; ++i) {
      if (known[i].elements->size() > 8) continue;
      for (const uint32_t own : *known[i].elements) {
        if (moving_[element(own).object]) continue;
        Matrix candidate;
        if (!WithoutWorld(known[i].mvp, object(own), candidate)) continue;
        int votes = 0;
        for (size_t j = first; j < n; ++j)
          votes += std::any_of(known[j].elements->begin(), known[j].elements->end(),
                               [&](uint32_t e) { return Offset(known[j].mvp, candidate, object(e), element(e)) < kSamePlace; });
        if (votes > best) {
          best = votes;
          viewProjection = candidate;
          found = true;
        }
      }
    }
  }
  if (!found) return false;

  // Objects that are not where the level file has them, for no camera of the frame.
  for (const Known& k : known) {
    if (k.batch < from || k.batch >= end) continue;  // e.g. a reflection
    double nearest = 1e30;
    uint32_t which = 0;
    for (const uint32_t e : *k.elements) {
      const double d = Offset(k.mvp, viewProjection, object(e), element(e));
      if (d < nearest) {
        nearest = d;
        which = element(e).object;
      }
    }
    if (nearest <= kMoved) continue;
    const bool elsewhere = std::any_of(cameras.begin(), cameras.end(), [&](const Matrix* c) {
      return std::any_of(k.elements->begin(), k.elements->end(), [&](uint32_t e) { return Offset(k.mvp, *c, object(e), element(e)) <= kMoved; });
    });
    if (!elsewhere) MarkMoving(which);
  }
  return true;
}

// ---- GPU ----------------------------------------------------------------------------------------------------

bool BakedOcclusion::CreatePipeline() {
  using namespace plume;
  using Range = RenderDescriptorRange;
  const Range ranges[4] = {Range(RenderDescriptorRangeType::TEXTURE, 0, 1), Range(RenderDescriptorRangeType::TEXTURE, 1, 1),
                           Range(RenderDescriptorRangeType::TEXTURE, 2, 1), Range(RenderDescriptorRangeType::SAMPLER, 3, 1)};
  RenderDescriptorSetDesc sd(ranges, 4);
  const RenderPushConstantRange pc(0, 0, 0, sizeof(Consts), RenderShaderStageFlag::PIXEL);
  RenderPipelineLayoutDesc ld;
  ld.descriptorSetDescs = &sd;
  ld.descriptorSetDescsCount = 1;
  ld.pushConstantRanges = &pc;
  ld.pushConstantRangesCount = 1;
  layout_ = device_->createPipelineLayout(ld);
  if (!layout_) return false;
  vs_ = device_->createShader(vsBlob_.data, vsBlob_.size, "ApplyVS", shaderFormat_);
  ps_ = device_->createShader(psBlob_.data, psBlob_.size, "ApplyPS", shaderFormat_);
  RenderGraphicsPipelineDesc pd;
  pd.pipelineLayout = layout_.get();
  pd.vertexShader = vs_.get();
  pd.pixelShader = ps_.get();
  pd.renderTargetFormat[0] = colorFormat_;
  RenderBlendDesc& blend = pd.renderTargetBlend[0];  // scene * factor, alpha stays
  blend.blendEnabled = true;
  blend.srcBlend = RenderBlend::ZERO;
  blend.dstBlend = RenderBlend::SRC_COLOR;
  blend.blendOp = RenderBlendOperation::ADD;
  blend.srcBlendAlpha = RenderBlend::ZERO;
  blend.dstBlendAlpha = RenderBlend::ONE;
  blend.blendOpAlpha = RenderBlendOperation::ADD;
  pd.renderTargetCount = 1;
  pd.primitiveTopology = RenderPrimitiveTopology::TRIANGLE_LIST;
  pd.cullMode = RenderCullMode::NONE;
  pipe_ = device_->createGraphicsPipeline(pd);
  RenderSamplerDesc linear;
  linear.minFilter = linear.magFilter = RenderFilter::LINEAR;
  linear.mipmapMode = RenderMipmapMode::NEAREST;
  linear.addressU = linear.addressV = linear.addressW = RenderTextureAddressMode::CLAMP;
  sampler_ = device_->createSampler(linear);
  return gpu_->Valid(pipe_.get()) && sampler_;
}

void BakedOcclusion::Upload(plume::RenderCommandList* list) {
  using namespace plume;
  constexpr uint32_t kSide = kPerRow * kAoBrick, kLayer = kAoBrick * 2;  // one layer of the atlas: 256 x 256 x 16 texels
  const uint32_t bricks = uint32_t(incoming_.keys.size()), layers = std::max(1u, (bricks + kSlab - 1) / kSlab);
  if (layers * kLayer > 2048) {  // more than Direct3D 12 allows; no level comes near it
    incoming_ = {};
    uploading_ = false;
    return;
  }
  if (!next_.atlas) {
    next_.depth = layers * kLayer;
    std::copy_n(incoming_.origin, 3, next_.origin);
    next_.atlas = device_->createTexture(RenderTextureDesc::Texture3D(kSide, kSide, next_.depth, 1, RenderFormat::R8G8B8A8_UNORM));
    next_.atlasView = next_.atlas->createTextureView(RenderTextureViewDesc::Texture3D(RenderFormat::R8G8B8A8_UNORM));
    next_.entries = kTableWidth;
    while (next_.entries < 2 * bricks) next_.entries *= 2;
    const uint32_t rows = next_.entries / kTableWidth;
    next_.table = device_->createTexture(RenderTextureDesc::Texture2D(kTableWidth, rows, 1, RenderFormat::R32G32_UINT));
    auto buffer = device_->createBuffer(RenderBufferDesc::UploadBuffer(uint64_t(next_.entries) * 8));
    auto* t = static_cast<uint32_t*>(buffer->map());
    std::vector<uint32_t> entries(size_t(next_.entries) * 2, 0xFFFFFFFFu);
    for (uint32_t b = 0; b < bricks; ++b) {
      uint32_t i = (incoming_.keys[b] * 2654435761u) >> 7;
      for (;; ++i) {
        i &= next_.entries - 1;
        if (entries[2 * i] == 0xFFFFFFFFu) break;
      }
      entries[2 * i] = incoming_.keys[b];
      entries[2 * i + 1] = b;
    }
    std::memcpy(t, entries.data(), entries.size() * 4);
    buffer->unmap();
    list->barriers(RenderBarrierStage::COPY, RenderTextureBarrier(next_.table.get(), RenderTextureLayout::COPY_DEST));
    list->copyTextureRegion(RenderTextureCopyLocation::Subresource(next_.table.get()),
                            RenderTextureCopyLocation::PlacedFootprint(buffer.get(), RenderFormat::R32G32_UINT, kTableWidth, rows, 1, kTableWidth));
    list->barriers(RenderBarrierStage::GRAPHICS, RenderTextureBarrier(next_.table.get(), RenderTextureLayout::SHADER_READ));
    list->barriers(RenderBarrierStage::COPY, RenderTextureBarrier(next_.atlas.get(), RenderTextureLayout::COPY_DEST));
    retired_.push_back({3, std::move(buffer), {}, nullptr});
  }
  if (uploaded_ < layers) {  // 4 MB
    auto buffer = device_->createBuffer(RenderBufferDesc::UploadBuffer(uint64_t(kSide) * kSide * kLayer * 4));
    auto* dst = static_cast<uint8_t*>(buffer->map());
    for (uint32_t b = uploaded_ * kSlab; b < std::min(bricks, (uploaded_ + 1) * kSlab); ++b) {
      const uint8_t* src = incoming_.texels.data() + size_t(b) * kAoBrickBytes;
      const uint32_t x = b % kPerRow * kAoBrick, y = b / kPerRow % kPerRow * kAoBrick;
      for (uint32_t z = 0; z < kLayer; ++z)
        for (uint32_t row = 0; row < uint32_t(kAoBrick); ++row, src += kAoBrick * 4)
          std::memcpy(dst + ((size_t(z) * kSide + y + row) * kSide + x) * 4, src, kAoBrick * 4);
    }
    buffer->unmap();
    list->copyTextureRegion(RenderTextureCopyLocation::Subresource(next_.atlas.get()),
                            RenderTextureCopyLocation::PlacedFootprint(buffer.get(), RenderFormat::R8G8B8A8_UNORM, kSide, kSide, kLayer, kSide),
                            0, 0, uploaded_ * kLayer);
    retired_.push_back({3, std::move(buffer), {}, nullptr});
    ++uploaded_;
  }
  if (uploaded_ < layers) return;
  list->barriers(RenderBarrierStage::GRAPHICS, RenderTextureBarrier(next_.atlas.get(), RenderTextureLayout::SHADER_READ));
  if (!ready_) shownAt_ = Clock::now();  // appears softly; a replaced result differs only a little
  retired_.push_back({3, nullptr, std::move(grid_), std::move(set_)});
  grid_ = std::move(next_);
  next_ = {};
  incoming_ = {};
  uploading_ = false;
  ready_ = true;
}

BakedOcclusion::Consts BakedOcclusion::Constants(const std::array<double, 16>& vp, const double (&r)[9], uint32_t w, uint32_t h,
                                                 const View& view, float strength) const {
  // ndc.x * w = row0 * (p, 1), ndc.y * w = row1 * (p, 1), w = row3 * (p, 1): p = eye + w * inverse(rows) * (ndc.x, ndc.y, 1).
  Consts c{};
  for (int i = 0; i < 3; ++i) {
    c.rayX[i] = float(r[3 * i]);
    c.rayY[i] = float(r[3 * i + 1]);
    c.rayZ[i] = float(r[3 * i + 2]);
    c.eye[i] = float(-(r[3 * i] * vp[3] + r[3 * i + 1] * vp[7] + r[3 * i + 2] * vp[15]) -
                     double(grid_.origin[i]) * kAoCells * kAoVoxel);
  }
  c.rect[0] = 2.0f / view.w;
  c.rect[1] = -2.0f / view.h;
  c.rect[2] = -1.0f - 2.0f * view.x / view.w;
  c.rect[3] = 1.0f + 2.0f * view.y / view.h;
  const double ww = vp[12] * vp[12] + vp[13] * vp[13] + vp[14] * vp[14];
  const double za = (vp[8] * vp[12] + vp[9] * vp[13] + vp[10] * vp[14]) / ww;  // depth = za + zb / w
  c.depthFog[0] = float(vp[11] - za * vp[15]);
  c.depthFog[1] = float(za);
  c.depthFog[2] = view.fog[2];
  c.depthFog[3] = view.fog[0] > 0 ? 1.0f / std::max(view.fog[2] - view.fog[1], 1e-3f) : 0.0f;
  c.atlas[0] = c.atlas[1] = 1.0f / float(kPerRow * kAoBrick);
  c.atlas[2] = 1.0f / float(grid_.depth);
  const float shown = std::chrono::duration<float>(Clock::now() - shownAt_).count();
  constexpr float kExponent = 1.8f;  // the contrast of the real-time effect, see kReach in occlusion_bake.cpp
  c.atlas[3] = kExponent * strength * std::clamp(shown, 0.0f, 1.0f);
  c.size[0] = grid_.entries - 1;
  c.size[1] = w;
  c.size[2] = h;
  return c;
}

bool BakedOcclusion::Run(plume::RenderCommandList* list, plume::RenderTexture* depth, const plume::RenderTextureView* depthSrv,
                         plume::RenderFramebuffer* color, uint32_t w, uint32_t h, const std::array<double, 16>& vp,
                         const View& view, float strength) {
  using namespace plume;
  if (failed_ || !device_ || !(view.w > 0 && view.h > 0)) return false;
  if (!pipe_ && !CreatePipeline()) {
    failed_ = true;
    return false;
  }
  if (firstPicture_) {
    firstPicture_ = false;
    char text[160];
    std::snprintf(text, sizeof text, "baked occlusion: %s is drawn for the first time %.0f ms after the work began, shadows %s",
                  level_.c_str(), std::chrono::duration<double, std::milli>(Clock::now() - startedAt_).count(),
                  ready_ ? "ready" : "not ready yet");
    if (log_) log_(text);
  }
  if (!ready_) return false;
  double r[9];
  if (!Invert3(&vp[0], &vp[4], &vp[12], r)) return false;
  if (!set_) {
    const RenderDescriptorRange ranges[4] = {
        RenderDescriptorRange(RenderDescriptorRangeType::TEXTURE, 0, 1), RenderDescriptorRange(RenderDescriptorRangeType::TEXTURE, 1, 1),
        RenderDescriptorRange(RenderDescriptorRangeType::TEXTURE, 2, 1), RenderDescriptorRange(RenderDescriptorRangeType::SAMPLER, 3, 1)};
    set_ = device_->createDescriptorSet(RenderDescriptorSetDesc(ranges, 4));
    set_->setTexture(0, depth, RenderTextureLayout::DEPTH_READ, depthSrv);
    set_->setTexture(1, grid_.table.get(), RenderTextureLayout::SHADER_READ);
    set_->setTexture(2, grid_.atlas.get(), RenderTextureLayout::SHADER_READ, grid_.atlasView.get());
    set_->setSampler(3, sampler_.get());
  }
  const Consts c = Constants(vp, r, w, h, view, strength);
  list->barriers(RenderBarrierStage::GRAPHICS, RenderTextureBarrier(depth, RenderTextureLayout::DEPTH_READ));
  list->setFramebuffer(color);
  list->setViewports(RenderViewport(0.0f, 0.0f, float(w), float(h)));
  list->setScissors(RenderRect(int32_t(view.x), int32_t(view.y), int32_t(std::ceil(view.x + view.w)), int32_t(std::ceil(view.y + view.h))));
  list->setGraphicsPipelineLayout(layout_.get());
  list->setPipeline(pipe_.get());
  list->setGraphicsDescriptorSet(set_.get(), 0);
  list->setGraphicsPushConstants(0, &c);
  list->drawInstanced(3, 1, 0, 0);
  list->barriers(RenderBarrierStage::GRAPHICS, RenderTextureBarrier(depth, RenderTextureLayout::DEPTH_WRITE));
  return true;
}

}  // namespace r3plume
