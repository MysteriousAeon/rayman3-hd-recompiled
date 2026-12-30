// G6-P316: see the edit that puts this here (switch_fixes.py). Leaves out what the draw overwrites from the copies between render targets
// that come before it. True: r3hd_cutout_ is the overwritten rectangle, nothing in it needs to be copied.
bool RenderTargetCache::R3HDLeaveOutClearedCopies(reg::RB_DEPTHCONTROL depth, uint32_t color_mask, const Shader& vertex_shader) {
  static const bool off = [] {
    const char* v = std::getenv("R3HD_SKIP_CLEARED_COPY");
    return v && std::string_view(v) == "off";
  }();
  size_t before = 0;
  for (const auto& copies : last_update_transfers_) before += copies.size();
  const RegisterFile& regs = register_file();
  if (off || !before || regs.Get<reg::VGT_DRAW_INITIATOR>().num_indices != 3) return false;

  // Does every pixel in the rectangle pass, with all its samples?
  const Shader* pixels = r3hd_pixel_shader;
  const bool pass = (!depth.z_enable || depth.zfunc == xenos::CompareFunction::kAlways) &&
                    (!depth.stencil_enable || (depth.stencilfunc == xenos::CompareFunction::kAlways &&
                                               (!depth.backface_enable || depth.stencilfunc_bf == xenos::CompareFunction::kAlways))) &&
                    (!pixels || (!pixels->kills_pixels() && !pixels->writes_depth() && !pixels->memexport_eM_written() &&
                                 !draw_util::DoesCoverageDependOnAlpha(regs.Get<reg::RB_COLORCONTROL>())));
  // Is everything overwritten in each target that a copy goes to?
  const auto whole = [](xenos::StencilOp op) { return op == xenos::StencilOp::kReplace || op == xenos::StencilOp::kZero; };
  bool overwrites = pass;
  if (!last_update_transfers_[0].empty()) {
    bool any_depth_source = false;
    for (const Transfer& copy : last_update_transfers_[0]) {
      if (copy.source && copy.source->key().is_depth) {
        any_depth_source = true;
        break;
      }
    }
    const bool depth_cleared = depth.z_enable && depth.z_write_enable;
    const bool stencil_cleared = depth.stencil_enable && whole(depth.stencilzpass) &&
                                 (!depth.backface_enable || whole(depth.stencilzpass_bf)) &&
                                 regs.Get<reg::RB_STENCILREFMASK>().stencilwritemask == 0xFF;
    // Depth-only clears (e.g. shadow map depth=00000076) over repurposed color EDRAM tiles need no stencil transfer.
    overwrites = overwrites && depth_cleared && (!any_depth_source || stencil_cleared);
  }
  for (uint32_t i = 0; i < xenos::kMaxColorRenderTargets; ++i) {
    if (last_update_transfers_[1 + i].empty()) continue;
    overwrites = overwrites && pixels && pixels->writes_color_target(i) && (color_mask >> (4 * i) & 0xF) == 0xF &&
                 regs[reg::RB_BLENDCONTROL::rt_register_indices[i]] == 0x00010001;  // source * 1 + destination * 0
  }
  uint32_t c[4] = {};
  const bool rectangle = overwrites && draw_extent_estimator_.R3HDRectangle(vertex_shader, c);
  size_t after = before;
  if (rectangle) {
    r3hd_cutout_ = {c[0], c[1], c[2] - c[0], c[3] - c[1]};
    after = 0;
    for (uint32_t i = 0; i < 1 + xenos::kMaxColorRenderTargets; ++i) {
      std::vector<Transfer>& copies = last_update_transfers_[i];
      if (copies.empty()) continue;
      const RenderTargetKey key = last_update_accumulated_render_targets_[i]->key();
      std::erase_if(copies, [&](const Transfer& copy) {
        return !copy.GetRectangles(key.base_tiles, key.GetPitchTiles(), key.msaa_samples, key.Is64bpp(), nullptr, &r3hd_cutout_);
      });
      after += copies.size();
    }
  }
  static std::vector<uint64_t> said;  // each kind once, for the report
  const uint64_t kind = uint64_t(depth.value) << 32 ^ uint64_t(c[2]) << 20 ^ uint64_t(c[3]) << 8 ^ before << 4 ^ after << 1 ^ uint64_t(pixels != nullptr);
  if (said.size() < 24 && std::find(said.begin(), said.end(), kind) == said.end()) {
    said.push_back(kind);
    REXGPU_INFO("R3HD clear copies={} left={} passes={} overwrites={} depth={:08X} colors={:X} pixel_shader={} rectangle={} {},{}-{},{}", before, after,
                pass, overwrites, depth.value, color_mask, pixels != nullptr, rectangle, c[0], c[1], c[2], c[3]);
  }
  return rectangle;
}
